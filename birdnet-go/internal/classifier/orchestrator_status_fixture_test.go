package classifier

import (
	"context"
	"sync"
	"testing"
	"time"

	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/datastore"
	"github.com/tphakala/birdnet-go/internal/testutil"
)

const statusReadBound = 5 * time.Second

type blockedStatusModel struct {
	*BirdNET
	started chan struct{}
	release chan struct{}
}

func (m *blockedStatusModel) Predict(context.Context, [][]float32) ([]datastore.Results, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	close(m.started)
	<-m.release
	return nil, nil
}

// BlockedStatusOrchestratorForTest publishes a model through the production load
// hook, then blocks inside the real PredictModelTimed entry and native locks.
// It is test-only so the external HTTP integration test needs no production seam.
func BlockedStatusOrchestratorForTest(t *testing.T) *Orchestrator {
	t.Helper()
	model := &blockedStatusModel{BirdNET: publishedMetadataBirdNET(t), started: make(chan struct{}), release: make(chan struct{})}
	o := &Orchestrator{Settings: model.Settings, models: map[string]*modelEntry{RegistryIDBirdNETV24: {instance: model}}}
	o.publishLoadedModelLocked(RegistryIDBirdNETV24, model.Settings, 2)
	done := make(chan struct{})
	var predictErr error
	go func() {
		defer close(done)
		_, _, predictErr = o.PredictModelTimed(context.Background(), RegistryIDBirdNETV24, nil)
	}()
	var releaseOnce sync.Once
	t.Cleanup(func() {
		releaseOnce.Do(func() { close(model.release) })
		testutil.WaitForChannel(t, done, statusReadBound, "blocked inference did not finish")
		require.NoError(t, predictErr)
		globalInferenceCounters.Delete(RegistryIDBirdNETV24)
		dropInferenceHealth(RegistryIDBirdNETV24)
	})
	testutil.WaitForChannel(t, model.started, statusReadBound, "real PredictModelTimed did not enter model")
	entry := o.models[RegistryIDBirdNETV24]
	locked := entry.mu.TryLock()
	if locked {
		entry.mu.Unlock()
	}
	require.False(t, locked, "production entry lock must remain held through Predict")
	return o
}
