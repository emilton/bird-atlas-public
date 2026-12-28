package analysis

import (
	"fmt"
	"io"
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/audiocore/buffer"
	"github.com/tphakala/birdnet-go/internal/classifier"
	"github.com/tphakala/birdnet-go/internal/logger"
)

// The production allocation must preserve a bounded 15-second reader stall,
// without changing window/overlap PCM, and still expose sustained overload.
func TestAnalysisRing_SixWindowReservePreservesPCMAndReportsOverflow(t *testing.T) {
	t.Parallel()
	spec := classifier.ModelRegistry[classifier.RegistryIDBirdNETV24].Spec
	const (
		bytesPerSecond  = 96000
		stallSeconds    = 15
		overflowSeconds = 21
	)
	payload := make([]byte, overflowSeconds*bytesPerSecond)
	for i := range payload {
		payload[i] = byte(i*131 + (i >> 8) + (i >> 16))
	}
	for _, overlap := range []time.Duration{750 * time.Millisecond, 1500 * time.Millisecond} {
		for _, chunkSize := range []int{2048, 32768} {
			t.Run(fmt.Sprintf("overlap_%v_chunk_%d", overlap, chunkSize), func(t *testing.T) {
				t.Parallel()
				capacity, overlapBytes, step := analysisBufferGeometry(spec, overlap)
				require.Equal(t, 18*bytesPerSecond, capacity)
				makeBuffer := func(capacity int) *buffer.AnalysisBuffer {
					b, err := buffer.NewAnalysisBuffer(capacity, overlapBytes, step, "bounded-stall",
						logger.NewSlogLogger(io.Discard, logger.LogLevelError, time.UTC), nil)
					require.NoError(t, err)
					return b
				}
				write := func(b *buffer.AnalysisBuffer, pcm []byte) {
					for at := 0; at < len(pcm); at += chunkSize {
						require.NoError(t, b.Write(pcm[at:min(at+chunkSize, len(pcm))]))
					}
				}
				b := makeBuffer(capacity)
				write(b, payload[:stallSeconds*bytesPerSecond])
				require.Zero(t, b.Stats().LostBytes)
				read := 0
				for read+step <= stallSeconds*bytesPerSecond {
					window, info, release, err := b.ReadWindow()
					require.NoError(t, err)
					assert.Equal(t, payload[read:read+step], window[overlapBytes:])
					if read >= overlapBytes {
						assert.Equal(t, payload[read-overlapBytes:read], window[:overlapBytes])
					}
					read += step
					assert.Equal(t, int64(read), info.EndPos)
					release()
				}
				assert.Zero(t, b.Stats().LostBytes)
				assert.Equal(t, int64(read/step), b.Stats().WindowsRead)
				oldReserve := makeBuffer(4 * spec.ClipSizeBytes())
				write(oldReserve, payload[:stallSeconds*bytesPerSecond])
				assert.Equal(t, int64(3*bytesPerSecond), oldReserve.Stats().LostBytes,
					"the former 12-second bound loses the same 15-second stall")
				overload := makeBuffer(capacity)
				write(overload, payload)
				assert.Equal(t, int64(3*bytesPerSecond), overload.Stats().LostBytes,
					"the new reserve remains bounded and reports every overwritten byte")
			})
		}
	}
}
