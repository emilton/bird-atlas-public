package classifier

import (
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/conf"
	"github.com/tphakala/birdnet-go/internal/testutil"
)

func publishedMetadataBirdNET(t *testing.T) *BirdNET {
	t.Helper()
	settings := &conf.Settings{}
	settings.BirdNET.Labels = []string{"Species one", "Species two", "Species three"}
	bn := &BirdNET{
		Settings: settings,
		ModelInfo: ModelInfo{ID: RegistryIDBirdNETV24, Name: "Custom regional model", Backend: BackendONNX,
			Quantization: QuantizationINT8, CustomPath: "/models/regional.onnx", NumSpecies: 6522,
			Spec:          ModelSpec{SampleRate: 48000, ClipLength: 3 * time.Second},
			ConfigAliases: []string{"birdnet"}, SupportedLocales: []string{"en-us"}},
		primaryPath: pathResolution{resolved: modelFileSet{model: "/models/resolved.onnx", labels: "/models/regional.txt"}, substituted: true, repairable: true},
	}
	bn.publishIdentity()
	bn.setRuntimeInfo(deviceCPU, BackendONNX, string(QuantizationINT8))
	return bn
}

// A long native call owns bn.mu. Published metadata and the status readers must
// still return, while retaining the loaded backend, custom labels and path.
func TestBirdNET_PublishedMetadataDoesNotWaitForInference(t *testing.T) {
	bn := publishedMetadataBirdNET(t)
	o := &Orchestrator{Settings: bn.Settings, models: map[string]*modelEntry{RegistryIDBirdNETV24: {instance: bn}}}
	bn.mu.Lock()
	done := make(chan struct{})
	var count int
	var info ModelInfo
	var path pathResolution
	var infos []ModelInfo
	var health []ModelInferenceHealth
	go func() {
		defer close(done)
		count = bn.NumSpecies()
		info, path = bn.identitySnapshot()
		infos = o.ModelInfos()
		health = o.InferenceHealth()
	}()
	t.Cleanup(func() { bn.mu.Unlock(); <-done })
	testutil.WaitForChannel(t, done, 5*time.Second, "published status waited for the native inference lock")
	assert.Equal(t, 3, count)
	assert.Equal(t, BackendONNX, info.Backend)
	assert.Equal(t, QuantizationINT8, info.Quantization)
	assert.Equal(t, "/models/regional.onnx", info.CustomPath)
	assert.Equal(t, "/models/resolved.onnx", path.resolved.model)
	assert.True(t, path.repairable)
	require.Len(t, infos, 1)
	assert.Equal(t, 3, infos[0].NumSpecies)
	assert.Equal(t, BackendONNX, infos[0].Backend)
	require.Len(t, health, 1)
	assert.Equal(t, BackendONNX, health[0].Backend)
}

func TestBirdNET_PublishedMetadataIsOwnedAndRestorable(t *testing.T) {
	t.Parallel()
	bn := publishedMetadataBirdNET(t)
	saved := bn.identity.Load()
	bn.ModelInfo.ConfigAliases[0] = "uncommitted"
	bn.ModelInfo.SupportedLocales[0] = "uncommitted"
	bn.ModelInfo.Backend = BackendTFLite
	bn.Settings.BirdNET.Labels = append(bn.Settings.BirdNET.Labels, "Species four")
	info := bn.LiveModelInfo()
	assert.Equal(t, []string{"birdnet"}, info.ConfigAliases)
	assert.Equal(t, []string{"en-us"}, info.SupportedLocales)
	assert.Equal(t, BackendONNX, info.Backend)
	assert.Equal(t, 3, info.NumSpecies)
	assert.Equal(t, 3, bn.NumSpecies())
	info.ConfigAliases[0] = "caller mutation"
	info.SupportedLocales[0] = "caller mutation"
	assert.Equal(t, []string{"birdnet"}, bn.LiveModelInfo().ConfigAliases)
	assert.Equal(t, []string{"en-us"}, bn.LiveModelInfo().SupportedLocales)
	bn.publishIdentity()
	assert.Equal(t, 4, bn.NumSpecies())
	assert.Equal(t, BackendTFLite, bn.LiveModelInfo().Backend)
	bn.identity.Store(saved)
	assert.Equal(t, 3, bn.NumSpecies())
	assert.Equal(t, BackendONNX, bn.LiveModelInfo().Backend)
}
