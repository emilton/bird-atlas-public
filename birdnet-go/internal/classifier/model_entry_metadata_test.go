package classifier

import (
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/conf"
	"github.com/tphakala/birdnet-go/internal/errors"
)

func TestEntryMetadataOwnsValuesAndTombstone(t *testing.T) {
	t.Parallel()
	bn := publishedMetadataBirdNET(t)
	entry := &modelEntry{instance: bn}
	o := &Orchestrator{Settings: bn.Settings, models: map[string]*modelEntry{RegistryIDBirdNETV24: entry}}
	o.publishLoadedModelLocked(RegistryIDBirdNETV24, bn.Settings, 2)
	saved := entry.metadata.Load()
	require.NotNil(t, saved)
	bn.ModelInfo.ConfigAliases[0] = "uncommitted"
	bn.ModelInfo.SupportedLocales[0] = "uncommitted"
	bn.Settings.BirdNET.Labels = append(bn.Settings.BirdNET.Labels, "new label")
	bn.publishIdentity()
	infos := o.ModelInfos()
	require.Len(t, infos, 1)
	assert.Equal(t, 3, infos[0].NumSpecies)
	assert.Equal(t, []string{"birdnet"}, infos[0].ConfigAliases)
	infos[0].ConfigAliases[0] = "caller mutation"
	infos[0].SupportedLocales[0] = "caller mutation"
	assert.Equal(t, []string{"birdnet"}, o.ModelInfos()[0].ConfigAliases)
	assert.Equal(t, []string{"en-us"}, o.ModelInfos()[0].SupportedLocales)
	o.dropModelRuntime(RegistryIDBirdNETV24, entry)
	assert.Empty(t, o.ModelInfos(), "a tombstone must not fall back to a still-present instance")
	device, backend, precision := o.GetModelRuntimeInfo(RegistryIDBirdNETV24)
	assert.Equal(t, deviceUnknown, device)
	assert.Empty(t, backend)
	assert.Empty(t, precision)
	assert.True(t, saved.loaded, "a captured immutable view survives teardown")
	assert.Equal(t, 3, saved.info.NumSpecies)
}

func TestEntryMetadataFollowsSuccessfulAndFailedReloads(t *testing.T) {
	// Not parallel: loader and settings isolation mutates global test state.
	o := newSnapshotTestOrchestrator(t, 2, []string{RegistryIDPerchV2}, "")
	require.NoError(t, o.LoadModel(RegistryIDPerchV2))
	device, backend, precision := o.GetModelRuntimeInfo(RegistryIDPerchV2)
	assert.Equal(t, deviceCPU, device)
	assert.Equal(t, BackendONNX, backend)
	assert.Empty(t, precision)
	swapped, err := o.reloadEntry(RegistryIDPerchV2, func(_ *Orchestrator, _ *conf.Settings, _ int) (ModelInstance, error) {
		return &runtimeSnapFake{id: RegistryIDPerchV2, device: "GPU", backend: BackendOpenVINO}, nil
	}, reloadOpts{threads: 2})
	require.NoError(t, err)
	require.True(t, swapped)
	device, backend, _ = o.GetModelRuntimeInfo(RegistryIDPerchV2)
	assert.Equal(t, "GPU", device)
	assert.Equal(t, BackendOpenVINO, backend)
	infos := o.ModelInfos()
	require.Len(t, infos, 1)
	assert.Equal(t, BackendONNX, infos[0].Backend, "file identity must remain distinct from the actual runtime provider")
	assert.Equal(t, 7, infos[0].NumSpecies, "the loaded labels override the static catalog count")
	_, err = o.reloadEntry(RegistryIDPerchV2, func(_ *Orchestrator, _ *conf.Settings, _ int) (ModelInstance, error) {
		return nil, errors.NewStd("candidate build failed")
	}, reloadOpts{threads: 2})
	require.Error(t, err)
	device, backend, _ = o.GetModelRuntimeInfo(RegistryIDPerchV2)
	assert.Equal(t, "GPU", device)
	assert.Equal(t, BackendOpenVINO, backend, "failed reload must preserve the still-serving provider")
	require.NoError(t, o.UnloadModel(RegistryIDPerchV2))
	assert.Empty(t, o.ModelInfos())
	device, backend, _ = o.GetModelRuntimeInfo(RegistryIDPerchV2)
	assert.Equal(t, deviceUnknown, device)
	assert.Empty(t, backend)
}

func TestEntryMetadataUnpublishedFallbackRemainsLive(t *testing.T) {
	t.Parallel()
	model := &mockModelInstance{id: "unpublished", numSpecies: 3, backend: BackendONNX}
	o := newTestOrchestrator(t, model)
	assert.Equal(t, 3, o.ModelInfos()[0].NumSpecies)
	model.numSpecies = 5
	assert.Equal(t, 5, o.ModelInfos()[0].NumSpecies)
	entry := o.models[model.id]
	assert.Nil(t, entry.metadata.Load(), "fallback must not cache mutable test literals")
	entry.instance = nil
	assert.Empty(t, o.ModelInfos())
}
