package classifier

// modelEntryMetadata contains only construction-published values. It retains no
// ModelInstance, labels or native session that teardown could free or mutate.
type modelEntryMetadata struct {
	loaded  bool
	info    ModelInfo
	runtime ModelRuntimeSnapshot
}

// newEntryMetadata is called before an instance serves inference, or with its
// lifecycle lock held. File identity and runtime provider stay separate, while
// the species count always comes from the loaded labels rather than the catalog.
func newEntryMetadata(registryID string, instance ModelInstance, runtime *ModelRuntimeSnapshot) *modelEntryMetadata {
	if instance == nil {
		return &modelEntryMetadata{}
	}
	var info ModelInfo
	if provider, ok := instance.(liveModelInfoProvider); ok {
		info = provider.LiveModelInfo()
	} else {
		var exists bool
		info, exists = ModelRegistry[registryID]
		if !exists {
			info = ModelInfo{ID: instance.ModelID(), Name: instance.ModelName(), Spec: instance.Spec()}
		}
	}
	info.NumSpecies = runtime.NumSpecies
	return &modelEntryMetadata{loaded: true, info: cloneModelInfo(&info), runtime: *runtime}
}

func (entry *modelEntry) metadataSnapshot(registryID string) *modelEntryMetadata {
	if view := entry.metadata.Load(); view != nil {
		return view
	}
	// Unpublished test literals have no load hook. Preserve their historical
	// locked behavior without lazily publishing a stale mutable test instance.
	entry.mu.Lock()
	defer entry.mu.Unlock()
	if entry.instance == nil {
		return &modelEntryMetadata{}
	}
	runtime := newModelRuntimeSnapshot(registryID, entry.instance, 0)
	return newEntryMetadata(registryID, entry.instance, &runtime)
}
