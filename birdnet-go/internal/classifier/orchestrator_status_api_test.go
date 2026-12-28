package classifier_test

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/labstack/echo/v4"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/tphakala/birdnet-go/internal/analysis/processor"
	"github.com/tphakala/birdnet-go/internal/api/v2/apitest"
	"github.com/tphakala/birdnet-go/internal/api/v2/system"
	"github.com/tphakala/birdnet-go/internal/classifier"
	"github.com/tphakala/birdnet-go/internal/testutil"
)

const statusReadBound = 5 * time.Second

// This exercises both production orchestrator locks and the complete HTTP
// handler, including ModelManager, Processor, runtime metadata and health calls.
func TestGetInferenceStatus_DuringRealOrchestratorPredict(t *testing.T) {
	// Not parallel: apitest publishes settings and inference health is global.
	e := echo.New()
	core := apitest.NewCore(t, apitest.WithEcho(e))
	orch := classifier.BlockedStatusOrchestratorForTest(t)
	core.Processor = &processor.Processor{Bn: orch}
	core.ModelManager = classifier.NewModelManager(t.TempDir(), orch, core.CurrentSettings())
	handler := &system.Handler{Core: core}
	request := httptest.NewRequest(http.MethodGet, "/api/v2/system/inference", http.NoBody)
	response := httptest.NewRecorder()
	ctx := e.NewContext(request, response)
	done := make(chan struct{})
	var callErr error
	go func() { defer close(done); callErr = handler.GetInferenceStatus(ctx) }()
	testutil.WaitForChannel(t, done, statusReadBound, "status blocked behind the production inference entry lock")
	require.NoError(t, callErr)
	require.Equal(t, http.StatusOK, response.Code)
	var value system.InferenceStatusResponse
	require.NoError(t, json.Unmarshal(response.Body.Bytes(), &value))
	require.Len(t, value.Models, 1)
	assert.Equal(t, "ONNX", value.Models[0].Backend)
	assert.Equal(t, "INT8", value.Models[0].Quantization)
	assert.Equal(t, 3, value.Models[0].NumSpecies)
	assert.Equal(t, "CPU", value.Models[0].Device)
	assert.Contains(t, value.DefaultTargets, classifier.RegistryIDBirdNETV24)
	assert.Len(t, orch.InferenceHealth(), 1)
}
