package system

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/labstack/echo/v4"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/api/v2/apitest"
	"github.com/tphakala/birdnet-go/internal/audiocore"
	"github.com/tphakala/birdnet-go/internal/audiocore/engine"
)

func TestGetInferenceStatus_AnalysisBufferLossAndLifetime(t *testing.T) {
	// Core publishes settings; do not parallelize this test.
	e := echo.New()
	core := apitest.NewCore(t, apitest.WithEcho(e))
	handler := &Handler{Core: core}
	request := func() AudioMetricsInfo {
		t.Helper()
		recorder := httptest.NewRecorder()
		ctx := e.NewContext(httptest.NewRequest(http.MethodGet, "/api/v2/system/inference", http.NoBody), recorder)
		require.NoError(t, handler.GetInferenceStatus(ctx))
		require.Equal(t, http.StatusOK, recorder.Code)
		var response InferenceStatusResponse
		require.NoError(t, json.Unmarshal(recorder.Body.Bytes(), &response))
		return response.Audio
	}
	assert.NotNil(t, request().AnalysisBuffers, "missing engine must report [] rather than null or omitted")
	assert.Empty(t, request().AnalysisBuffers)
	eng := engine.New(t.Context(), &engine.Config{Logger: audiocore.GetLogger()}, nil)
	t.Cleanup(eng.Stop)
	core.Engine.Store(eng)
	manager := eng.BufferManager()
	require.NoError(t, manager.AllocateAnalysis("source", "model", 8, 0, 8))
	ab, err := manager.AnalysisBuffer("source", "model")
	require.NoError(t, err)
	require.NoError(t, ab.Write(make([]byte, 8)))
	require.NoError(t, ab.Write(make([]byte, 4)))
	first := request().AnalysisBuffers
	require.Len(t, first, 1)
	assert.Equal(t, int64(4), first[0].LostBytes, "router drops alone cannot reveal overwritten unread audio")
	assert.Equal(t, int64(12), first[0].WrittenBytes)
	assert.Equal(t, int64(2), first[0].WriteCalls)
	assert.Zero(t, first[0].WindowsRead)
	ab.Reset()
	reset := request().AnalysisBuffers
	require.Len(t, reset, 1)
	assert.Equal(t, first[0].InstanceID, reset[0].InstanceID)
	assert.NotEqual(t, first[0].Generation, reset[0].Generation)
	assert.Equal(t, first[0].LostBytes, reset[0].LostBytes)
	manager.DeallocateAnalysis("source", "model")
	assert.Empty(t, request().AnalysisBuffers)
	require.NoError(t, manager.AllocateAnalysis("source", "model", 8, 0, 8))
	replacement := request().AnalysisBuffers
	require.Len(t, replacement, 1)
	assert.NotEqual(t, first[0].InstanceID, replacement[0].InstanceID)
	assert.Zero(t, replacement[0].LostBytes)
	raw, err := json.Marshal(replacement[0])
	require.NoError(t, err)
	var fields map[string]json.RawMessage
	require.NoError(t, json.Unmarshal(raw, &fields))
	for _, name := range []string{"sourceId", "modelId", "instanceId", "generation", "writtenBytes", "lostBytes", "windowsRead", "writeCalls"} {
		assert.Contains(t, fields, name)
	}
}
