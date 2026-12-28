"""D-Bus value doubles for mocked unit tests on development hosts without Linux D-Bus.

Real interface/association checks must run on Linux with python3-dbus. These
tests replace the bus/radio with mocks and exercise only our control logic.
"""
import sys
import types

try:
    import dbus
except ModuleNotFoundError:
    dbus = types.ModuleType('dbus')
    class DBusException(Exception):
        def __init__(self, *args, name='org.freedesktop.DBus.Error.Failed'):
            super().__init__(*args)
            self.name = name
        def get_dbus_name(self):
            return self.name
    def no_bus(*args, **kwargs):
        raise AssertionError('A mocked unit test tried to use a real system bus')
    dbus.DBusException = DBusException
    dbus.Interface = dbus.SystemBus = no_bus
    dbus.UInt32 = dbus.Int32 = int
    dbus.Boolean, dbus.ByteArray = bool, bytes
    dbus.Dictionary = lambda value=None, **kwargs: dict(value or {})
    dbus.Array = lambda value, **kwargs: list(value)
    sys.modules['dbus'] = dbus
