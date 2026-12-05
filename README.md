# Line Awaaz: prototype

Voice agent for an automotive shop floor, built for Build with Gemini, PS 01
(Voice-Powered Enterprise Knowledge & Decision Agent). Team Sigma Forge.

It covers two scenes:

1. **On the line.** A supervisor announces that part of an operator's task was missed or
   not done properly. The agent finds the work instruction, explains the correct method and
   reaction plan in the speaker's language, reads back, then logs the deviation and creates
   the recheck task. On repeat misses it recommends a quality hold.
2. **Daily production meeting.** The manager or a supervisor asks about yesterday's defects.
   The agent answers line by line, links each defect to logged task misses and past
   countermeasures, and turns spoken countermeasures into tasks with owner and due date.

## What you need

- Python 3.10 or newer
- Google Chrome
- Headphones with a mic (so the mic does not pick up the agent's own voice)
- A Google Cloud project with billing or credits attached

## 1. Google Cloud setup (about 10 minutes)

1. Go to https://console.cloud.google.com, create a project, and note its **project ID**.
2. Attach your hackathon credits or billing account to the project (Billing page).
3. Install the gcloud CLI: https://cloud.google.com/sdk/docs/install
4. In a terminal:

   ```
   gcloud auth login
   gcloud config set project YOUR_PROJECT_ID
   gcloud services enable aiplatform.googleapis.com
   gcloud auth application-default login
   gcloud auth application-default set-quota-project YOUR_PROJECT_ID
   ```

**Fallback if gcloud gives trouble:** create an API key at https://aistudio.google.com/apikey
and use Option B in `.env`. The app works the same way.

## 2. Install and run

Windows (Command Prompt), from this folder:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
notepad .env
python -m uvicorn app.server:app --port 8000
```

Mac or Linux:

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # then edit it
python -m uvicorn app.server:app --port 8000
```

In `.env`, set `GOOGLE_CLOUD_PROJECT` to your project ID. Then open
**http://localhost:8000** in Chrome, press **Start**, allow the microphone, and speak.

After the first setup you can just double-click `run.bat`.

## 3. Check it works

- The lamp next to the name turns green and the status says "Listening".
- Say: "Line 2, station 7 pe hinge bolt torque marking miss ho gaya."
- The agent should name WI-L2-S07, ask to confirm, and after "haan" the Agent actions
  panel shows a saved deviation and recheck task.
- No mic handy? Type the same sentence in the box under the transcript.

Offline tests (no Google account needed): `pip install httpx` then `python tests/test_all.py`.

## If something goes wrong

| What you see | What to do |
|---|---|
| "No Gemini credentials found" | `.env` is missing or still has `your-project-id` |
| Error mentions permission, 403 or API not enabled | Run the `gcloud services enable` and `application-default` commands again; check billing is attached |
| Error mentions model not found | The model name differs for your account or region. Open the Live API page in the Google Cloud docs, copy a model ID from its supported models table, and set `LIVE_MODEL=` in `.env` |
| Agent hears itself and stops mid-sentence | Use headphones |
| Disconnects after several minutes | Live sessions are time-limited. Press Stop, then Start |
| Replies in English when you spoke Hindi | Speak a full sentence in Hindi first; it follows the speaker's language |
| Mic blocked | Use `http://localhost:8000` exactly (not an IP address) and allow the mic in Chrome |

## How it is built

```
Browser (static/)            Server (app/)                      Google
mic -> 16 kHz PCM  --WS-->   server.py relay   --Live API-->    Gemini native audio
speaker <- 24 kHz PCM <----  tools.py actions  <-- tool calls --
transcript, actions, latency store.py (SQLite), knowledge.py (documents)
```

- `app/agent.py`: the agent's instructions and Gemini Live configuration.
- `app/tools.py`: the nine actions. Rules are in code: every write needs a confirmed
  read-back, and recheck counts and hold thresholds come from the work instruction.
- `app/knowledge.py` and `data/knowledge/`: sample SOPs, work instructions and 8D reports.
- `app/store.py`: mock plant systems in one SQLite file, seeded with yesterday's sample data.
- `static/`: one page with the mic, transcript, sources, action timeline, latency and
  review board. The "factory noise" switch mixes machine noise into the mic for the demo.

## What is simplified compared with the idea deck

This prototype was built for a one-day deadline, so some parts of the deck's architecture
are stood in by simpler pieces. Say this openly if judges ask.

| In the deck | In this prototype |
|---|---|
| Gemini Enterprise data stores and connectors | Keyword search over local sample documents |
| Firestore and BigQuery | One local SQLite file |
| ADK agent | Direct Gemini Live session with function calling |
| React app | Plain HTML and JavaScript |
| Cloud Run | Runs on a laptop (a Dockerfile is included for Cloud Run) |

All plant data here is invented sample data. Do not load real company documents.

## Optional: deploy to Cloud Run

Not needed for the demo video. Untested, provided as a starting point:

```
gcloud run deploy line-awaaz --source . --region us-central1 --allow-unauthenticated \
  --set-env-vars GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID,GOOGLE_CLOUD_LOCATION=us-central1 \
  --timeout 900
```

The Cloud Run service account needs the "Vertex AI User" role.
