# NDR Rescue

When a Dellivery courier cannot hand over a cash-on-delivery parcel, this agent messages the customer in English, Hinglish, Hindi or Tamil, fixes the problem and writes the result to the transport system (TMS). The desk sees every conversation and can take over.

Built for India AI Open 2026, Round 2, Forward Deployed Engineer (Build).

- **Live:** https://ndr-rescue-brown.vercel.app
- **Try it as a customer:** open the live link and start a chat. Stay silent to see the reminder and the voice call.
- **Console test login:** user `desk`, password `rescue-671ff3d8` (all data is made up)

More: [discovery note](docs/discovery.md) · [architecture](ARCHITECTURE.md) · [evals](docs/evals.md)

## Feature status
| | Requirement | Status |
|---|---|---|
| M1 | Discovery note | Done, `docs/discovery.md` |
| M2 | TMS client: retries, backoff, rate limit, pagination, idempotent writes | Done, `app/tms.py`, `app/outbox.py` |
| M3 | Conversation agent, one reminder, polite closing | Done, `app/agent.py`, `app/nlu.py` |
| M4 | Write-back and timeline per shipment | Done, with a "Compare with the TMS" button |
| M5 | Ops console: filters, takeover, metrics | Done, `/console` |
| M6 | Masking, no promises, STOP | Done, `app/privacy.py` and fixed replies |
| G1 | Eval harness and cost per rescue | Done, `evals/` and the Results tab |
| G2 | Settings per brand | Done, Brands tab |
| Bonus | Pincode check, replies in Hindi and Tamil script | Done |
| Bonus | Voice call after no reply | Done as a call in the browser with keypad answers. It does not dial real phones |
| | Real WhatsApp delivery | Not built. The chat is a web page |

Most customers in the live pilot feed are **simulated**: they replay the client's sample conversations against real sandbox shipments. The console labels them.

## Run it
You need Python 3.12 and Postgres.
```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
createdb ndr && createdb ndr_test
cp .env.example .env            # set DESK_PASSWORD
set -a && . ./.env && set +a
python -m app.db                # creates the tables
uvicorn app.main:app --port 8000
```
Or `docker compose up --build`, which brings its own Postgres. With an empty `TMS_API_KEY` the app creates its own sandbox key on first start. All settings are explained in [.env.example](.env.example).

## Deploy it (Vercel and Supabase, free plans)
1. Create a Supabase project. Run `deploy/supabase_role.sql` as `postgres` with `-v app_password=...`.
2. Set `DATABASE_URL` to the transaction pooler (port 6543) with user `ndr_app.<project ref>`, then run `python -m app.db`.
3. In Vercel, set `DATABASE_URL`, `SESSION_SECRET`, `DESK_PASSWORD`, `EVAL_HOOKS`, `PUBLIC_URL`, `PILOT_BATCH` and `SIMULATED_CUSTOMERS`, then `vercel deploy --prod`.
4. Run `deploy/supabase.sql` as `postgres`. It makes Supabase call `/api/jobs/tick` every minute. The secret is
   `python -c "from app import auth; print(auth.sign('tick'))"` with the same `SESSION_SECRET`.

## Test it
```bash
python -m pytest                                    # TMS failures, safety rules, HTTP contract
python -m evals.run --chaos                         # all conversations on a failing TMS
python -m evals.run --live https://your-app --n 20  # through the hooks, on the real sandbox
```

## Test hooks
Enabled with `EVAL_HOOKS=1`.
```
POST /api/eval/conversations                 {"awb", "tms_api_key"}  -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages   {"text"}                -> {"messages": [{"text"}]}
```
An empty `text` stands for "no reply yet": the first one returns the reminder, the second hands over to the desk.

## AI usage log
| Where | Tool | What it did | How it was checked |
|---|---|---|---|
| Held-out eval messages | Claude Code | Wrote 136 extra customer messages | Scored before fixing anything; first-run scores are in `docs/evals.md` |
| Hindi and Tamil replies | Claude Code | Wrote the translations | Not yet reviewed by a native speaker |
| Discovery note, architecture | Claude Code | Drafted from the brief, the call and the data | Numbers recomputed from the events file |
| In the product | Any OpenAI-compatible model, optional | Sorts masked messages that the rules cannot read | Cannot write replies or book anything; off unless configured |

**Where AI is not used on purpose:** STOP, address reading, the final "yes", all wording sent to customers, and every write to the TMS.
