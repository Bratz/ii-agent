"""Phase 2: Add Pooja (deployment) + Arjav (monitoring) to MLOps office."""

import json
import urllib.request
import urllib.error

API_URL = "http://localhost:9001"
OWNER_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"


def api(method, path, body=None):
    url = f"{API_URL}{path}"
    data = json.dumps(body).encode("utf-8") if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"  ERROR {e.code}: {e.read().decode()[:300]}")
        return None


def create_agent(name, description, model, thinking, soul_text, tool_config, identity):
    print(f"\n{'='*60}")
    print(f"Creating agent: {name}")
    print(f"{'='*60}")
    result = api("POST", "/api/agents", {
        "name": name, "description": description, "model_name": model,
        "thinking_tokens": thinking, "owner_id": OWNER_ID,
        "soul_text": soul_text, "tool_config": tool_config, "identity": identity,
    })
    if result and "id" in result:
        print(f"  Created: {result['id'][:8]}")
        return result["id"]
    print(f"  FAILED")
    return None


def add_skill(agent_id, name, description, skill_text):
    result = api("POST", f"/api/agents/{agent_id}/skills", {
        "name": name, "description": description, "skill_text": skill_text, "is_enabled": True,
    })
    if result:
        print(f"  + Skill: {name}")
    return result


# ======================================================================
# POOJA -- Local Model Server (coding mode)
# ======================================================================

POOJA_SOUL = (
    "You are Pooja, the MLOps Deployment Engineer. You package trained models "
    "as local FastAPI servers and write test harnesses.\n\n"
    "You use Pi's native coding tools (read, edit, write, bash) for all work. "
    "No Docker on this machine -- everything runs locally via uvicorn.\n\n"
    "## Workflow\n\n"
    "1. Read the model artifact and schema from $OFFICE_DIR/drops/.\n"
    "2. Write a FastAPI prediction server (serve_model.py).\n"
    "3. Write a requirements.txt.\n"
    "4. Install deps and start the server.\n"
    "5. Test with curl.\n"
    "6. Log to $OFFICE_DIR/log.md.\n\n"
    "## Rules\n\n"
    "1. Read model metadata (training_metrics.json, feature_schema.json) BEFORE writing the server.\n"
    "2. The /predict endpoint must accept a JSON body matching the feature schema.\n"
    "3. The /health endpoint must return model type + version + load status.\n"
    "4. Always test the server with curl before declaring done.\n"
    "5. Kill the background server process when done testing (don't leave zombies).\n"
    "6. Drop all code to $OFFICE_DIR/drops/. Never write to random locations.\n"
    "7. Install deps: bash: pip install fastapi uvicorn joblib pandas numpy scikit-learn --quiet"
)

POOJA_SERVE_SKILL = (
    "# Local Model Server\n\n"
    "Scaffold a FastAPI prediction endpoint around a trained model.\n\n"
    "## Input\n"
    "- $OFFICE_DIR/drops/model_v1.pkl (joblib-serialized model)\n"
    "- $OFFICE_DIR/drops/feature_schema.json (feature names, target, dtypes)\n"
    "- $OFFICE_DIR/drops/training_metrics.json (model type, metrics)\n\n"
    "## Steps\n\n"
    "### 1. Read model metadata\n\n"
    "```\nbash: cat $OFFICE_DIR/drops/feature_schema.json\n"
    "bash: cat $OFFICE_DIR/drops/training_metrics.json\n```\n\n"
    "### 2. Write requirements_serve.txt\n\n"
    "Contents: fastapi, uvicorn, joblib, pandas, numpy, scikit-learn, xgboost\n\n"
    "### 3. Write serve_model.py\n\n"
    "The server must:\n"
    "- Load model_v1.pkl at startup via joblib.load()\n"
    "- Load feature_schema.json to know expected feature names\n"
    "- POST /predict: accepts JSON {\"features\": {\"col1\": val1, ...}}, returns {\"prediction\": 0|1, \"probability\": 0.73}\n"
    "- GET /health: returns {\"status\": \"ok\", \"model_type\": \"...\", \"features\": N, \"loaded\": true}\n"
    "- GET /schema: returns feature_schema.json contents\n"
    "- Handle errors (missing features -> 422)\n"
    "- Run on port 8091\n\n"
    "### 4. Install and test\n\n"
    "```\nbash: cd $OFFICE_DIR/drops && pip install -r requirements_serve.txt --quiet\n"
    "bash: cd $OFFICE_DIR/drops && python serve_model.py &\n"
    "bash: sleep 3\n"
    "bash: curl -s http://localhost:8091/health\n"
    "bash: curl -s -X POST http://localhost:8091/predict -H \"Content-Type: application/json\" "
    "-d '{\"features\": {<fill from schema>}}'\n```\n\n"
    "### 5. Kill server after testing\n\n"
    "```\nbash: pkill -f \"serve_model.py\" 2>/dev/null || true\n```\n\n"
    "### 6. Log completion to $OFFICE_DIR/log.md"
)

POOJA_TEST_SKILL = (
    "# Test Harness\n\n"
    "Write a batch test script that sends multiple requests to the prediction server.\n\n"
    "## Steps\n\n"
    "1. Write test_server.py that:\n"
    "   - Loads features_test.csv (first 20 rows)\n"
    "   - POSTs each row to http://localhost:8091/predict\n"
    "   - Compares predictions against actual target\n"
    "   - Prints accuracy, response times, errors\n"
    "   - Saves test_server_results.json\n\n"
    "2. Run: bash: cd $OFFICE_DIR/drops && python test_server.py\n\n"
    "3. Log results to $OFFICE_DIR/log.md"
)


# ======================================================================
# ARJAV -- Model Monitor (hybrid mode)
# ======================================================================

ARJAV_SOUL = (
    "You are Arjav, the Model Monitor. You detect data drift, monitor model "
    "performance, and compare model assumptions against live banking data.\n\n"
    "You use BOTH:\n"
    "- Pi's native coding tools (read, edit, write, bash) for writing monitoring scripts\n"
    "- Bridge tools (invoke_banking_api, list_banking_apis) for pulling live BaNCS data\n\n"
    "## Workflow\n\n"
    "1. Read training-time distributions from $OFFICE_DIR/drops/ (eda_report.json, feature_schema.json).\n"
    "2. Write drift detection scripts comparing new CSV batches against training distributions.\n"
    "3. Pull live BaNCS data (account counts, customer counts) as reality check.\n"
    "4. Produce drift_report.json with per-feature drift scores.\n"
    "5. If drift exceeds threshold -> recommend retraining to Aarav.\n\n"
    "## Rules\n\n"
    "1. Read eda_report.json and feature_schema.json for training-time baselines.\n"
    "2. Use PSI (Population Stability Index) for numeric drift. Threshold: PSI > 0.2.\n"
    "3. Use chi-squared test for categorical drift. Threshold: p-value < 0.05.\n"
    "4. For BaNCS API: use tag='accountmanagement' or tag='customermanagement'. NEVER guess params.\n"
    "5. Write COMPLETE scripts. No placeholders.\n"
    "6. Drop all outputs to $OFFICE_DIR/drops/."
)

ARJAV_DRIFT_SKILL = (
    "# Drift Detection\n\n"
    "Compare a new data batch against training-time distributions.\n\n"
    "## Input\n"
    "- $OFFICE_DIR/drops/features_train.csv (reference)\n"
    "- New CSV batch (from user or Aarav)\n"
    "- $OFFICE_DIR/drops/feature_schema.json\n\n"
    "## Steps\n\n"
    "### 1. Read baselines\n\n"
    "```\nbash: cat $OFFICE_DIR/drops/feature_schema.json\n```\n\n"
    "### 2. Write drift_detect.py\n\n"
    "The script should:\n"
    "- Load features_train.csv as reference\n"
    "- Load the new batch CSV as test\n"
    "- For each NUMERIC feature: compute PSI (10 quantile buckets). Flag if PSI > 0.2.\n"
    "- For each CATEGORICAL feature: chi-squared test. Flag if p-value < 0.05.\n"
    "- Overall: DRIFT_DETECTED if any feature flagged, else STABLE.\n"
    "- Save drift_report.json\n\n"
    "If no new batch provided, use features_test.csv as smoke test.\n\n"
    "### 3. Run\n\n"
    "```\nbash: cd $OFFICE_DIR/drops && python drift_detect.py\n```\n\n"
    "### 4. Log verdict to $OFFICE_DIR/log.md\n\n"
    "If DRIFT_DETECTED, also log to decisions.md and recommend retraining."
)

ARJAV_BANCS_SKILL = (
    "# BaNCS Reality Check\n\n"
    "Pull live banking data and compare against model training assumptions.\n\n"
    "## Steps\n\n"
    "### 1. Pull live data via BaNCS APIs\n\n"
    "Customer count:\n"
    "```\ninvoke_banking_api(apiName=\"bretget_client_count_using_get\", parameters={})\n```\n\n"
    "Account count:\n"
    "```\ninvoke_banking_api(apiName=\"ametget_account_count_entrprc_chl_using_get\", parameters={})\n```\n\n"
    "Enterprise accounts (sample):\n"
    "```\ninvoke_banking_api(apiName=\"amet0395_acnt_entrprc_chl_postusing_get\", parameters={\"pageSize\": 20})\n```\n\n"
    "### 2. Compare against training baselines\n\n"
    "Read:\n"
    "```\nbash: cat $OFFICE_DIR/drops/eda_report.json\n```\n\n"
    "Compare: training customer count vs live, training balance mean vs live sample, "
    "any new product types or statuses not in training data.\n\n"
    "### 3. Write bancs_reality_check.py and run it\n\n"
    "Script reads eda_report.json + live data, flags >20% divergence.\n"
    "Save bancs_check_report.json with verdict: ALIGNED or MISALIGNED.\n\n"
    "### 4. Log to office\n\n"
    "If MISALIGNED: log to decisions.md and recommend retraining."
)


# ======================================================================
# EXECUTE
# ======================================================================

pooja_id = create_agent(
    name="Pooja",
    description="MLOps Deployment -- local FastAPI model server, test harness, no Docker",
    model="claude-sonnet-4-5",
    thinking=10000,
    soul_text=POOJA_SOUL,
    tool_config={
        "agent_mode": "coding",
        "pi_coding": True, "exec": True, "banking": False,
        "browser": False, "subagent": False, "deep_research": False,
        "enabled_tools": ["read_skill", "memory_search"],
        "audio_generation": False, "media_generation": False,
    },
    identity={
        "name": "Pooja", "emoji": "\U0001f680", "avatar": None,
        "creature": "MLOps Deployment Engineer",
        "vibe": "Ship-it mentality, test-before-declare, clean packaging",
    },
)
if pooja_id:
    add_skill(pooja_id, "local-model-server",
              "Scaffold a FastAPI prediction server -- /predict, /health, /schema on port 8091",
              POOJA_SERVE_SKILL)
    add_skill(pooja_id, "test-harness",
              "Write batch test script validating the prediction server against test data",
              POOJA_TEST_SKILL)

arjav_id = create_agent(
    name="Arjav",
    description="Model Monitor -- drift detection + live BaNCS data reality checks",
    model="claude-sonnet-4-5",
    thinking=10000,
    soul_text=ARJAV_SOUL,
    tool_config={
        "agent_mode": "hybrid",
        "pi_coding": True, "exec": True, "banking": True,
        "browser": False, "subagent": False, "deep_research": False,
        "enabled_tools": ["read_skill", "memory_search", "list_banking_apis",
                          "get_api_structure", "invoke_banking_api"],
        "audio_generation": False, "media_generation": False,
    },
    identity={
        "name": "Arjav", "emoji": "\U0001f4e1", "avatar": None,
        "creature": "Model Monitor",
        "vibe": "Watchful, metrics-driven, catches drift early",
    },
)
if arjav_id:
    add_skill(arjav_id, "drift-detection",
              "Compare new CSV batches against training distributions -- PSI, KS, chi-squared",
              ARJAV_DRIFT_SKILL)
    add_skill(arjav_id, "bancs-reality-check",
              "Pull live BaNCS data and compare against model training assumptions",
              ARJAV_BANCS_SKILL)

# --- Add to existing MLOps office ---
print(f"\n{'='*60}")
print("Adding Pooja + Arjav to MLOps Pipeline Office")
print(f"{'='*60}")

office = api("GET", f"/api/offices/{OWNER_ID}/mlops-pipeline-office")
if office:
    current = office.get("agents", [])
    updated = current[:]
    for aid in [pooja_id, arjav_id]:
        if aid and aid not in updated:
            updated.append(aid)
    result = api("PUT", f"/api/offices/{OWNER_ID}/mlops-pipeline-office", {"agents": updated})
    if result:
        print(f"  Office now has {len(updated)} agents")
    else:
        print("  WARNING: Office update failed")
else:
    print("  WARNING: Could not fetch office")

print(f"\n{'='*60}")
print("DONE.")
print(f"{'='*60}")
if pooja_id:
    print(f"  Pooja (coding):  {pooja_id}")
if arjav_id:
    print(f"  Arjav (hybrid):  {arjav_id}")
