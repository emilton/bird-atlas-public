package analysis

import (
	"bytes"
	"fmt"
	"io"
	"testing"
	"testing/synctest"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/audiocore/buffer"
	"github.com/tphakala/birdnet-go/internal/classifier"
	"github.com/tphakala/birdnet-go/internal/conf"
	"github.com/tphakala/birdnet-go/internal/logger"
)

const (
	transientRingOverlap       = 750 * time.Millisecond
	transientRingDuration      = 60 * time.Second
	transientRingWarmInference = 814 * time.Millisecond
	transientRingMeasuredStall = 11634500 * time.Microsecond
	transientRingSlowInference = 3510912 * time.Microsecond
	transientRingExtendedStall = 15 * time.Second
	transientRingLongStall     = 24 * time.Second
	transientRingWindows       = 6
	transientRingProducerPhase = 37 * time.Millisecond
)

type transientRingResult struct {
	stats           buffer.AnalysisBufferStats
	postStartupGaps int
	maxTimestampErr time.Duration
}

// transientRingPCM encodes the absolute source byte position, so duplicated or
// skipped fresh audio cannot look like a valid run of silence.
func transientRingPCM(position int64) byte {
	return byte(position ^ position>>8 ^ position>>16 ^ position>>24)
}

// simulateTransientRing uses production geometry and the real buffer. A single
// virtual clock merges rate-correct producer writes with a synchronous reader;
// a busy reader holds one pending100ms ticker event, as the monitor does.
func simulateTransientRing(t *testing.T, chunkBytes int, phase, stall time.Duration, sustained bool) transientRingResult {
	t.Helper()
	var result transientRingResult
	synctest.Test(t, func(t *testing.T) {
		spec := classifier.ModelRegistry[classifier.RegistryIDBirdNETV24].Spec
		capacity, overlapBytes, readSize := analysisBufferGeometry(spec, transientRingOverlap)
		windowSize := overlapBytes + readSize
		byteRate := int64(spec.EffectiveSampleRate() * conf.NumChannels * conf.BytesPerSample)
		ab, err := buffer.NewAnalysisBuffer(capacity, overlapBytes, readSize, "transient-ring-test",
			logger.NewSlogLogger(io.Discard, logger.LogLevelError, time.UTC), nil)
		require.NoError(t, err)
		generation := ab.Snapshot().Generation
		epoch := time.Now()
		advance := func(at time.Duration) {
			if left := at - time.Since(epoch); left > 0 {
				time.Sleep(left)
			}
		}
		chunk := make([]byte, chunkBytes)
		nextChunk := int64(1)
		writeUntil := func(until time.Duration) {
			for {
				at := phase + time.Duration(nextChunk*int64(chunkBytes))*time.Second/time.Duration(byteRate)
				if at > until {
					break
				}
				advance(at)
				for i := range chunk {
					chunk[i] = transientRingPCM((nextChunk-1)*int64(chunkBytes) + int64(i))
				}
				require.NoError(t, ab.Write(chunk))
				nextChunk++
			}
			advance(until)
		}
		previousTail := make([]byte, overlapBytes)
		expectedFresh := make([]byte, readSize)
		var windows int64
		var state monitorTickState
		read := func() bool {
			window, info, release, readErr := ab.ReadWindow()
			defer release()
			require.NoError(t, readErr)
			if len(window) == 0 {
				return false
			}
			require.Len(t, window, windowSize)
			require.Equal(t, generation, info.Generation)
			for i := range expectedFresh {
				expectedFresh[i] = transientRingPCM(info.EndPos - int64(readSize) + int64(i))
			}
			require.True(t, bytes.Equal(expectedFresh, window[overlapBytes:]), "fresh PCM at EndPos%d", info.EndPos)
			require.Equal(t, previousTail, window[:overlapBytes], "only the first overlap is zero-filled")
			copy(previousTail, window[len(window)-overlapBytes:])
			windows++
			if windows > 1 && info.Gap {
				result.postStartupGaps++
			}
			audio := state.windowAudio(info, int(byteRate))
			state.lastWindowAnalyzed = true
			captureEnd := epoch.Add(phase + time.Duration(info.EndPos)*time.Second/time.Duration(byteRate))
			difference := audio.EndAt.Sub(captureEnd)
			if difference < 0 {
				difference = -difference
			}
			result.maxTimestampErr = max(result.maxTimestampErr, difference)
			return true
		}
		for at := bufferMonitorPollInterval; at <= transientRingDuration; {
			writeUntil(at)
			busy := time.Duration(0)
			if read() {
				busy = transientRingWarmInference
				if sustained || windows == 1 {
					busy = stall
				}
			}
			nextTick := (at/bufferMonitorPollInterval + 1) * bufferMonitorPollInterval
			at = max(nextTick, at+busy)
		}
		writeUntil(transientRingDuration)
		for read() {
		}
		result.stats = ab.Stats()
	})
	return result
}

// TestAnalysisRing_BirdNETTransientStall preserves native-window audio during an
// isolated measured stall, while overload controls must still report loss.
func TestAnalysisRing_BirdNETTransientStall(t *testing.T) {
	t.Parallel()
	spec := classifier.ModelRegistry[classifier.RegistryIDBirdNETV24].Spec
	capacity, overlap, readSize := analysisBufferGeometry(spec, transientRingOverlap)
	assert.Equal(t, transientRingWindows*spec.ClipSizeBytes(), capacity)
	_, wantOverlap, wantRead := spec.BufferDimensions(transientRingOverlap)
	require.Equal(t, wantOverlap, overlap)
	require.Equal(t, wantRead, readSize)

	for _, workload := range []struct {
		name      string
		stall     time.Duration
		sustained bool
		lossless  bool
	}{
		{"isolated_measured_stall", transientRingMeasuredStall, false, true},
		{"extended_bounded_stall", transientRingExtendedStall, false, true},
		{"sustained_overload", transientRingSlowInference, true, false},
		{"longer_stall", transientRingLongStall, false, false},
	} {
		for _, chunk := range []int{2 << 10, 4 << 10, 32 << 10} {
			for _, phase := range []time.Duration{0, transientRingProducerPhase} {
				t.Run(fmt.Sprintf("%s/chunk%d/phase%s", workload.name, chunk, phase), func(t *testing.T) {
					result := simulateTransientRing(t, chunk, phase, workload.stall, workload.sustained)
					assert.LessOrEqual(t, result.maxTimestampErr, time.Nanosecond)
					if workload.lossless {
						assert.Zero(t, result.stats.LostBytes)
						assert.Zero(t, result.postStartupGaps)
						assert.Equal(t, result.stats.WrittenBytes/int64(readSize), result.stats.WindowsRead)
					} else {
						assert.Positive(t, result.stats.LostBytes, "finite headroom must expose overload")
						assert.Positive(t, result.postStartupGaps)
					}
				})
			}
		}
	}
}
