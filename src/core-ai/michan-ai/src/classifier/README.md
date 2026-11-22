# Mi-chan NLP Intent Classifier

## Overview

The NLP component of Mi-chan AI classifies Vietnamese text into a fixed set of smart-home intents. It is designed to provide an intent and a confidence score to the Backend over an HTTP API. The NLP service does not select a specific device or execute commands.

The Recommender System is a separate sibling component and is not documented here.

## Features

- Normalize Vietnamese text with Unicode NFC, lowercase conversion, punctuation cleanup, and whitespace normalization.
- Tokenize Vietnamese text with Underthesea.
- Train and evaluate TF-IDF intent classifiers:
  - Logistic Regression
  - Linear SVM with sigmoid probability calibration
- Load either saved model artifact and cache it in memory for inference.
- Serve predictions through FastAPI with optional Bearer token authentication.
- Validate the request text length and return a two-field prediction response.

Supported intents:

`TURN_ON_FAN`, `TURN_OFF_FAN`, `OPEN_DOOR`, `CLOSE_DOOR`, `TURN_ON_LIGHT`, `TURN_OFF_LIGHT`, `GET_ENV_STATUS`, `UNKNOWN`.

## Project Structure

```text
michan-ai/
├── config.py
├── requirements.txt
├── data/
│   └── intents.csv
├── models/
│   ├── logistic_regression.joblib
│   └── svm.joblib
├── reports/                         # Evaluation plots are written here
├── src/
│   ├── api/
│   │   └── main.py
│   ├── classifier/
│   │   ├── evaluate.py
│   │   ├── predict.py
│   │   ├── train.py
│   │   └── README.md                # This document
│   ├── preprocessing/
│   │   └── text_processor.py
│   └── recommender/                 # Separate component; not covered here
├── tests/
│   ├── test_api.py
│   └── test_classifier.py             
└── .env                             # Local settings; do not commit credentials
```

The paths below are relative to the project root unless noted otherwise:

| Path | Purpose |
| --- | --- |
| [`train.py`](./train.py) | Validates the dataset, trains both models, prints test metrics, and saves artifacts. |
| [`predict.py`](./predict.py) | Loads/caches model artifacts and predicts an intent and confidence. |
| [`../preprocessing/text_processor.py`](../preprocessing/text_processor.py) | Implements text normalization and Underthesea tokenization. |
| [`../api/main.py`](../api/main.py) | FastAPI application with `/health` and `/nlp`; the shared service also exposes `/recommend`. |
| [`../../config.py`](../../config.py) | Model selection, file paths, allowed intents, threshold, and API settings. |
| [`../../data/intents.csv`](../../data/intents.csv) | Training dataset with `text` and `intent` columns. |
| `../../models/logistic_regression.joblib` | Saved Logistic Regression model and associated vectorizer/metadata. |
| `../../models/svm.joblib` | Saved calibrated Linear SVM model and associated vectorizer/metadata. |
| [`../../tests/test_api.py`](../../tests/test_api.py) | API contract, latency, safety-example, input validation, and authentication tests. |
| [`../../tests/test_classifier.py`](../../tests/test_classifier.py) | Contains 31 classifier test cases. |
| [`../../requirements.txt`](../../requirements.txt) | Python dependencies (versions are not pinned). |

## Workflow

1. Training reads `data/intents.csv`, checks its columns, missing/empty values, allowed labels, and duplicates before and after preprocessing.
2. Preprocessing normalizes text and tokenizes it with Underthesea.
3. The dataset is split into training and test sets with an 80/20 stratified split and random state `42`.
4. A TF-IDF vectorizer using 1–3 grams and sublinear term frequency is fitted on the training data.
5. Logistic Regression and calibrated Linear SVM are trained and evaluated separately. Each artifact is saved under `models/`.
6. At service startup, the selected artifact is loaded and warmed up. For each request, the same preprocessing and vectorizer are used to predict the most likely intent and its confidence.
7. The API returns the classification result to its caller. The Backend remains responsible for deciding whether to accept a low-confidence result and for any device-control behavior.

## Technologies & Dependencies

- Python 3.10 or later (the source uses modern union and built-in generic type syntax).
- scikit-learn: TF-IDF, classifiers, calibration, splitting, and evaluation.
- pandas and NumPy: dataset handling and numerical operations.
- Underthesea: Vietnamese word tokenization.
- joblib: model artifact persistence.
- FastAPI and Uvicorn: HTTP service.
- python-dotenv: optional loading of environment variables from `.env`.
- pytest, httpx, and matplotlib: tests and evaluation/reporting utilities.

The dependency list is in `requirements.txt`; it does not pin package versions.

## Installation

Run these commands from the project directory (the directory containing `requirements.txt`):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

The saved artifacts must be present in `models/` for the API and prediction commands to work. Installing dependencies does not train a model.

## Usage

### Start the API

From the project directory:

```powershell
python -m src.api.main
```

The default host is `127.0.0.1` and the default port is `9000`. `API_HOST` and `API_PORT` can be set through the process environment or `.env`. On startup, the service warms up the selected model; startup fails if that artifact cannot be loaded.

To check readiness:

```powershell
curl.exe http://127.0.0.1:9000/health
```

### Make a prediction through HTTP

```powershell
curl.exe -X POST http://127.0.0.1:9000/nlp `
  -H "Content-Type: application/json" `
  -d '{"text":"Bật quạt giúp tôi"}'
```

### Make a prediction from Python

Run from the project directory:

```powershell
python -c "from src.classifier.predict import predict_intent; print(predict_intent('Bật quạt giúp tôi'))"
```

### Select a model

`MODEL_NAME` accepts `logistic_regression` (the default) or `svm`. For example, in PowerShell:

```powershell
$env:MODEL_NAME = "svm"
python -m src.api.main
```

### Train, evaluate, and test

```powershell
python -m src.classifier.train
python -m src.classifier.evaluate
python -m pytest -v
```

**Caution:** training writes both `models/logistic_regression.joblib` and `models/svm.joblib`, replacing files with those names. Do not run training against artifacts that must be preserved. The evaluation command writes confusion-matrix and model-comparison images to `reports/`.

## Input & Output

### HTTP request

`POST /nlp` accepts a JSON object with one required string field, `text`. The API allows 1–4096 characters; blank text after trimming is rejected with HTTP 422.

```json
{
  "text": "Bật quạt giúp tôi"
}
```

### Successful response

The response body contains exactly `intent` and `confidence`:

```json
{
  "intent": "UNKNOWN",
  "confidence": 0.0
}
```

The response above illustrates the response shape only; it is not the expected prediction for the preceding request. Confidence is converted to a finite float and clamped to `[0, 1]`. The intent is constrained to the supported intent list; no entity, room, target, or device identifier is returned.

## Integration

The Backend can call `POST http://<host>:<port>/nlp` with JSON `{ "text": "..." }`. When `AI_CREDENTIAL` is configured, the request must include `Authorization: Bearer <token>`; when it is empty, the API skips authentication. Do not place credential values in source control or logs.

`GET /health` reports whether the configured model is loaded. The API response model is the two-field `{ "intent": string, "confidence": number }` shape.

**Confidence threshold behavior:** `CONFIDENCE_THRESHOLD` defaults to `0.6`, and `predict_intent` has an optional threshold mode. However, that mode is disabled by default, and the API calls prediction without enabling it. Therefore, a confidence below `0.6` does not automatically change the predicted intent to `UNKNOWN` in the current API. The Backend must apply its agreed acceptance rule unless this behavior is changed and reviewed.

The API and local tests provide an integration interface, but this repository does not establish that a live Backend deployment or production integration has been completed.

## Limitations

- The dataset currently contains 1,000 examples across eight intents (125 per intent). Test-set scores do not guarantee performance on unseen or production language.
- The model predicts one intent per request. It does not return entities, rooms, targets, or devices and does not resolve multiple-device ambiguity.
- Safety behavior for negation, conditional requests, unsupported devices, status questions, and ambiguous inputs is not comprehensively verified by the current tests.
- Low confidence is not automatically converted to `UNKNOWN` by the API, as described above.
- The checked-in test suite covers selected API behavior; `tests/test_classifier.py` is empty. Live Backend, deployment, and hardware integration are not verified by these local tests.
