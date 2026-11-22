
import { env, pipeline } from "@huggingface/transformers";
import { mlTelemetryApi } from "./api";

const MODEL_ID = "autodesk-ticket-classifier";
const MODEL_NAME = "autodesk-ticket-classifier-onnx-int8";

env.allowLocalModels = true;
env.allowRemoteModels = false;
env.localModelPath = "/models/";

let classifierPromise = null;

function sendTelemetry(eventType, errorCode = null) {
  const event = {
    event_id: crypto.randomUUID(),
    event_type: eventType,
    model_name: MODEL_NAME,
    runtime: "transformers.js-onnxruntime-web",
    execution_provider: "wasm",
  };

  if (errorCode) {
    event.error_code = errorCode;
  }

  // Telemetry must never block model loading or ticket submission.
  void mlTelemetryApi.recordEvents([event]).catch((error) => {
    console.warn("ML telemetry could not be recorded:", error);
  });
}

export async function loadTicketClassifier(progressCallback) {
  if (!classifierPromise) {
    classifierPromise = pipeline("text-classification", MODEL_ID, {
      device: "wasm",
      dtype: "q8",
      progress_callback: progressCallback,
    })
      .then((classifier) => {
        sendTelemetry("model_load_success");
        return classifier;
      })
      .catch((error) => {
        sendTelemetry("model_load_failure", "MODEL_LOAD_FAILED");
        classifierPromise = null;
        throw error;
      });
  }

  return classifierPromise;
}
