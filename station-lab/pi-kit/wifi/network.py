"""NetworkManager and Avahi control for the station's single Wi-Fi radio."""
import dbus
import socket
import time
import uuid
import station_name

NM = "org.freedesktop.NetworkManager"
BASE = "/org/freedesktop/NetworkManager"
PROPS = "org.freedesktop.DBus.Properties"
AP_IP = "192.168.4.1"
AP_NAME = "BirdAtlas"
AP_ID = "Bird Atlas setup"
HOME_ID = "Bird Atlas home"
IFACE = "wlan0"
NM_DEVICE_STATE_DISCONNECTED = 30  # First state in which NetworkManager can activate a profile.


def credentials(ssid, password):
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or any(ord(c) < 32 for c in ssid):
        raise ValueError("Enter a network name of 1–32 bytes.")
    if not isinstance(password, str) or not (8 <= len(password.encode()) <= 63 or
            (len(password) == 64 and all(c in "0123456789abcdefABCDEF" for c in password))):
        raise ValueError("Enter a personal Wi-Fi password of 8–63 bytes or a 64-digit hex key.")
    if any(ord(c) < 32 for c in password):
        raise ValueError("The password contains a control character.")


class Radio:
    def __init__(self):
        self.bus = dbus.SystemBus()
        self.manager = self.interface(BASE, NM)
        self.settings = self.interface(BASE + "/Settings", NM + ".Settings")
        self.device = self.manager.GetDeviceByIpIface(IFACE)
        self.group = None
        self.published = None

    def interface(self, path, iface):
        return dbus.Interface(self.bus.get_object(NM, path), iface)

    def property(self, path, iface, key):
        return self.interface(path, PROPS).Get(NM + "." + iface, key)

    def profile(self, path):
        return self.interface(path, NM + ".Settings.Connection")

    def profiles(self):
        return [(self.profile(p), self.profile(p).GetSettings()) for p in self.settings.ListConnections()]

    def homes(self):
        """Saved, enabled client profiles for this radio, most recently preferred first."""
        values = [(p, v) for p, v in self.profiles()
                  if v["connection"]["type"] == "802-11-wireless"
                  and v["connection"].get("interface-name", IFACE) in ("", IFACE)
                  and v["connection"].get("autoconnect", True)
                  and v.get("802-11-wireless", {}).get("mode", "infrastructure") == "infrastructure"]
        return sorted(values, key=lambda item: (
            int(item[1]["connection"].get("autoconnect-priority", 0)),
            int(item[1]["connection"].get("timestamp", 0))), reverse=True)

    def reconnect(self, attempt, timeout):
        # An active AP prevents NetworkManager autoconnect. Explicitly try a saved
        # profile, even when firmware cannot scan while serving hotspot clients.
        homes = self.homes()
        if not homes:
            return False
        return self.activate(homes[attempt % len(homes)][0], timeout)

    def setup_clients(self):
        from ap_clients import associated
        return associated()

    def create(self, ssid, password, *, setup=False, hidden=False):
        credentials(ssid, password)
        wifi = {"ssid": dbus.ByteArray(ssid.encode()), "mode": "ap" if setup else "infrastructure"}
        if setup:
            wifi.update(band="bg", channel=dbus.UInt32(6))
        else:
            wifi["hidden"] = dbus.Boolean(hidden)
        ip = {"method": "auto"}
        if setup:
            address = dbus.Dictionary({"address": AP_IP, "prefix": dbus.UInt32(24)}, signature="sv")
            ip = {"method": "manual", "address-data": dbus.Array([address], signature="a{sv}"),
                  "never-default": True}
        values = {"connection": {"id": AP_ID if setup else HOME_ID, "uuid": str(uuid.uuid4()),
                                 "type": "802-11-wireless", "interface-name": IFACE, "autoconnect": False},
                  "802-11-wireless": wifi,
                  "802-11-wireless-security": {"key-mgmt": "wpa-psk", "psk": password,
                                               "proto": dbus.Array(["rsn"], signature="s")},
                  "ipv4": ip, "ipv6": {"method": "disabled" if setup else "auto"}}
        path = self.settings.AddConnection(values) if setup else self.settings.AddConnectionUnsaved(values)
        return self.profile(path), values

    def setup_profile(self, password):
        credentials(AP_NAME, password)
        for profile, values in self.profiles():
            conn = values["connection"]
            if conn["id"] == AP_ID and values.get("802-11-wireless", {}).get("mode") == "ap":
                # A freshly individualized image may retain the template's AP
                # profile. The printed device key, not that profile, is authoritative.
                values['802-11-wireless'].update(ssid=dbus.ByteArray(AP_NAME.encode()), band='bg', channel=dbus.UInt32(6))
                values.setdefault('802-11-wireless-security', {}).update(**{'key-mgmt':'wpa-psk', 'psk':password})
                conn.update(**{'interface-name':IFACE, 'autoconnect':False})
                profile.Update(values)
                return profile
        return self.create(AP_NAME, password, setup=True)[0]

    def address(self):
        path = self.property(self.device, "Device", "Ip4Config")
        if path != "/":
            for item in self.property(path, "IP4Config", "AddressData"):
                return str(item["address"])
        return ""

    def active(self):
        self.shared_setup_active = False
        path = self.property(self.device, "Device", "ActiveConnection")
        if path == "/" or int(self.property(path, "Connection.Active", "State")) != 2:
            return "", ""
        name = str(self.property(path, "Connection.Active", "Id"))
        address = self.address()
        if address == AP_IP and int(self.property(self.device, 'Device.Wireless', 'Mode')) == 3:
            # Legacy setup profiles can have a different editable connection
            # name. Require the actual local AP mode, known address and exact
            # BirdAtlas SSID/profile mode before treating one as our setup AP.
            connection = self.property(path, 'Connection.Active', 'Connection')
            values = self.profile(connection).GetSettings()
            wifi = values.get('802-11-wireless', {})
            if wifi.get('mode') == 'ap' and bytes(wifi.get('ssid', b'')) == AP_NAME.encode():
                name = AP_ID
                self.shared_setup_active = values.get('ipv4', {}).get('method') == 'shared'
        return name, address

    def nearby(self, scan=False):
        adapter = self.interface(self.device, NM + ".Device.Wireless")
        if scan:
            try:
                adapter.RequestScan(dbus.Dictionary({}, signature="sv"))
            except dbus.DBusException:
                pass  # NetworkManager may already be scanning.
        names = set()
        for path in adapter.GetAccessPoints():
            try:
                name = bytes(self.property(path, "AccessPoint", "Ssid")).decode()
            except (dbus.DBusException, UnicodeError):
                continue
            if name and name != AP_NAME:
                names.add(name)
        return sorted(names, key=str.casefold)[:80]

    def activate(self, profile, timeout):
        if self.property(self.device, "Device", "State") < NM_DEVICE_STATE_DISCONNECTED:
            return False
        try:
            path = self.manager.ActivateConnection(profile.object_path, self.device, "/")
        except dbus.DBusException as exc:
            # The radio can be switched off between reading State and requesting activation.
            if (exc.get_dbus_name() == NM + ".UnknownConnection"
                    and self.property(self.device, "Device", "State") < NM_DEVICE_STATE_DISCONNECTED):
                return False
            raise
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            state = int(self.property(path, "Connection.Active", "State"))
            if state == 2 and self.address():
                return True
            if state >= 3:
                break
            time.sleep(0.5)
        return False

    def join(self, ssid, password, hidden):
        profile, values = self.create(ssid, password, hidden=hidden)
        committed = False
        try:
            if not self.activate(profile, 42):
                return False
            values["connection"].update(autoconnect=True, **{"autoconnect-priority": dbus.Int32(20)})
            profile.Update(values)
            committed = True
        finally:
            if not committed:
                profile.Delete()
        # Retire only former profiles created by this setup for this same SSID.
        for old, cfg in self.profiles():
            if old.object_path != profile.object_path and cfg["connection"]["id"] == HOME_ID and bytes(
                    cfg.get("802-11-wireless", {}).get("ssid", b"")) == ssid.encode():
                old.Delete()
        return True

    def publish(self, address):
        if address == self.published and self.group and self.group.GetState() in (1, 2):
            return
        if self.group:
            try:
                self.group.Free()
            except dbus.DBusException:
                pass
        self.group = self.published = None
        if address:
            avahi = "org.freedesktop.Avahi"
            server = dbus.Interface(self.bus.get_object(avahi, "/"), avahi + ".Server")
            group = dbus.Interface(self.bus.get_object(avahi, server.EntryGroupNew()), avahi + ".EntryGroup")
            group.AddAddress(socket.if_nametoindex(IFACE), 0, dbus.UInt32(16), "birdatlas.local", address)
            group.Commit()
            self.group, self.published = group, address

    def rename(self, value):
        name = station_name.validate(value)
        old = socket.gethostname().removesuffix('.local')
        avahi = "org.freedesktop.Avahi"
        server = dbus.Interface(self.bus.get_object(avahi, "/"), avahi + ".Server")
        if name != old:
            try:
                answer = server.ResolveHostName(-1, 0, name + '.local', 0, 0, timeout=7)
            except dbus.DBusException as error:
                if error.get_dbus_name() not in {avahi + '.TimeoutError', avahi + '.NotFoundError'}:
                    raise
            else:
                if str(answer[4]) not in {self.address(), AP_IP, '127.0.0.1'}:
                    raise ValueError("That station name is already in use. Choose another name.")
        station_name.rename(name)
        try:
            server.SetHostName(name)
        except dbus.DBusException as error:
            if error.get_dbus_name() == avahi + '.NoChangeError':
                return name  # Already advertised, including a hostnamectl race.
            if name != old:
                station_name.rename(old)
            raise
        return name
