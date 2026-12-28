package buffer_test

import (
	"sync"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/audiocore/buffer"
)

func TestAnalysisBufferSnapshot_LossResetAndReplacement(t *testing.T) {
	t.Parallel()
	const capacity = 8
	ab, err := buffer.NewAnalysisBuffer(capacity, 0, capacity, "source", newTestLogger(), nil)
	require.NoError(t, err)
	initial := ab.Snapshot()
	require.NotZero(t, initial.InstanceID)
	assert.Equal(t, initial.InstanceID, initial.Generation)
	assert.Zero(t, initial.WrittenBytes)
	assert.Zero(t, initial.LostBytes)
	assert.Zero(t, initial.WriteCalls)
	require.NoError(t, ab.Write(nil))
	assert.Zero(t, ab.Snapshot().WriteCalls, "empty callbacks are not delivered blocks")
	require.NoError(t, ab.Write(make([]byte, capacity)))
	require.NoError(t, ab.Write(make([]byte, capacity/2)))
	loss := ab.Snapshot()
	assert.Equal(t, int64(capacity+capacity/2), loss.WrittenBytes)
	assert.Equal(t, int64(capacity/2), loss.LostBytes)
	assert.Equal(t, int64(2), loss.WriteCalls)
	_, release, err := ab.Read()
	require.NoError(t, err)
	release()
	read := ab.Snapshot()
	assert.Equal(t, int64(1), read.WindowsRead)
	assert.Equal(t, loss.InstanceID, read.InstanceID)
	assert.Equal(t, loss.Generation, read.Generation)
	beforeStats := ab.Stats()
	ab.Reset()
	reset := ab.Snapshot()
	assert.Equal(t, initial.InstanceID, reset.InstanceID)
	assert.NotEqual(t, initial.Generation, reset.Generation)
	assert.Equal(t, beforeStats, reset.AnalysisBufferStats, "Reset must not hide lifetime counters")
	assert.Equal(t, read.WriteCalls, reset.WriteCalls, "Reset must not hide delivered-block history")
	assert.Error(t, ab.Write(make([]byte, capacity+1)))
	refused := ab.Snapshot()
	assert.Equal(t, reset.LostBytes+capacity+1, refused.LostBytes)
	assert.Equal(t, reset.WrittenBytes+capacity+1, refused.WrittenBytes)
	assert.Equal(t, reset.WriteCalls+1, refused.WriteCalls, "refused writes remain visible")
	replacement, err := buffer.NewAnalysisBuffer(capacity, 0, capacity, "source", newTestLogger(), nil)
	require.NoError(t, err)
	assert.NotEqual(t, reset.InstanceID, replacement.Snapshot().InstanceID)
	assert.NotEqual(t, reset.Generation, replacement.Snapshot().Generation)
	assert.Zero(t, replacement.Snapshot().LostBytes)
}

func TestAnalysisBufferSnapshot_ConcurrentObservation(t *testing.T) {
	t.Parallel()
	const iterations = 1000
	ab, err := buffer.NewAnalysisBuffer(8, 0, 4, "source", newTestLogger(), nil)
	require.NoError(t, err)
	instance := ab.Snapshot().InstanceID
	var workers sync.WaitGroup
	writeErrors := make(chan error, iterations)
	observations := make(chan buffer.AnalysisBufferSnapshot, iterations)
	workers.Go(func() {
		for range iterations {
			writeErrors <- ab.Write([]byte{1, 2})
		}
	})
	workers.Go(func() {
		for range iterations {
			ab.Reset()
		}
	})
	workers.Go(func() {
		for range iterations {
			observations <- ab.Snapshot()
		}
	})
	workers.Wait()
	close(writeErrors)
	close(observations)
	for err := range writeErrors {
		require.NoError(t, err)
	}
	var previousWritten int64
	for snapshot := range observations {
		assert.Equal(t, instance, snapshot.InstanceID)
		assert.NotZero(t, snapshot.Generation)
		assert.GreaterOrEqual(t, snapshot.WrittenBytes, previousWritten)
		assert.GreaterOrEqual(t, snapshot.WrittenBytes, snapshot.LostBytes)
		assert.Equal(t, snapshot.WriteCalls*2, snapshot.WrittenBytes, "counters must be one atomic observation")
		previousWritten = snapshot.WrittenBytes
	}
}

func TestManagerAnalysisSnapshots_LifecycleAndObservationCost(t *testing.T) {
	// AllocsPerRun requires a serial test so parallel work cannot skew its count.
	m := buffer.NewManager(newTestLogger())
	assert.NotNil(t, m.AnalysisBufferSnapshots())
	assert.Empty(t, m.AnalysisBufferSnapshots())
	require.NoError(t, m.AllocateAnalysis("source", "model", 1024*1024, 0, 8))
	ab, err := m.AnalysisBuffer("source", "model")
	require.NoError(t, err)
	require.NoError(t, ab.Write(make([]byte, 8)))
	before := ab.Stats()
	snapshots := m.AnalysisBufferSnapshots()
	require.Len(t, snapshots, 1)
	assert.Equal(t, "source", snapshots[0].SourceID)
	assert.Equal(t, "model", snapshots[0].ModelID)
	assert.Equal(t, before, snapshots[0].AnalysisBufferStats)
	assert.Equal(t, before, ab.Stats(), "observation must not consume or reset audio")
	allocations := testing.AllocsPerRun(100, func() { snapshots = m.AnalysisBufferSnapshots() })
	assert.LessOrEqual(t, allocations, float64(1), "one metadata slice; no PCM allocation")
	m.DeallocateAnalysis("source", "model")
	assert.Empty(t, m.AnalysisBufferSnapshots())
	require.NoError(t, m.AllocateAnalysis("source", "model", 8, 0, 8))
	assert.NotEqual(t, snapshots[0].InstanceID, m.AnalysisBufferSnapshots()[0].InstanceID)
}
