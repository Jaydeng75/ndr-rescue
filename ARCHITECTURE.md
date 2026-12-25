# Architecture

One Python process (FastAPI), one SQLite file, three static pages. No build step.

```mermaid
flowchart LR
  TMS[(TMS sandbox)]
  subgraph App
    W[worker.py<br/>feed sync, reminders, calls]
    A[agent.py<br/>state machine]
    N[nlu.py<br/>rules, 4 languages]
    L[llm.py<br/>masked second reader]
    R[replies.py<br/>fixed sentences]
    O[outbox.py<br/>saved writes]
    C[tms.py<br/>rate limit, retries]
    DB[(SQLite)]
  end
  Chat[Customer chat and voice call] <--> A
  Eval[Test hooks] <--> A
  Desk[Ops console] <--> A
  TMS -- NDR feed, webhook hint --> W --> A
  A --> N
  N -. not understood .-> L
  A --> R
  A --> O --> C --> TMS
  A --- DB
  O --- DB
```

## One customer message, step by step
1. `on_message` takes the lock for this shipment, so two quick replies cannot both act.
2. `nlu.read` turns the text into a `Reading`: day, slot, address parts, yes, no, STOP, anger, bargaining and so on.
3. If the rules found nothing and a model is configured, `llm.read` sorts a **masked** copy into one of 13 intents.
4. `respond` merges the reading into the plan (`draft`) and asks for the next missing part, or shows the whole plan.
5. On "yes", `carry_out` saves all writes in the outbox, then sends them in order.
6. The reply says "booked" only after the TMS accepted the write.

## How a write stays safe
The sandbox sometimes does the work and loses its answer. A plain retry would then book twice.

- Each decision is one row in `writes`, saved **before** the call. The row id is the `Idempotency-Key`.
- Every repeat uses that same key, also after a restart.
- A row leaves `pending` only on a clear answer: done, refused, or cancelled by STOP.
- A new decision gets a new key. A key built from the content would fail here: evening, then morning, then evening again would look like a repeat of the first.
- Booking the slot that is already booked writes nothing. One change is allowed, a second goes to the desk.

## What we learned from the sandbox
| Behaviour | What we do |
|---|---|
| New NDRs are added on the **last** page | `newest_open_ndrs` reads backwards until a page holds nothing new |
| Closed NDRs leave the list, so later ones move forward while we page | `iter_open_ndrs` steps back a page when the total shrinks; a full sweep runs every 30 minutes |
| It accepts "this morning" at 4 pm | We refuse slots that have passed |
| It accepts a new attempt after a confirmed return | We hand it to the desk |
| STOP leaves the NDR open in the feed | We read the shipment before the first message |
| All shipments made with `/v1/sandbox/ndr` share one phone number | STOP covers the phone in the pilot feed, and only the shipment for test and demo keys |

## Data model
| Table | Holds |
|---|---|
| `tenants` | One row per TMS key: pilot, demo or eval |
| `shipments` | Our copy of the NDR, updated from every TMS answer |
| `conversations` | State, status, who controls it (agent or human), the plan, outcome, timers, model tokens |
| `messages` | What was said, by customer, agent or desk |
| `events` | Append-only timeline per shipment |
| `writes` | The outbox: operation, payload, key, attempts, result |
| `opt_outs` | Hashed phone numbers that said STOP |
| `pincodes` | Pincode answers, kept for a day |
| `brands` | Tone, languages, allowed actions, voice call |

## Trade-offs
| Choice | Why | Cost |
|---|---|---|
| Rules first, model second | STOP must always work, addresses must stay here, and it is free and instant | New phrasings need new rules. The held-out eval sets measure this |
| Fixed replies, not generated ones | A template cannot promise a refund or invent a delivery date | Less natural small talk |
| Always confirm before writing | A wrong re-attempt costs a courier trip | One extra message |
| SQLite and one process | Simple to run and explain; locks and rate limits can live in memory | One machine. For all 2,000 brands: Postgres, a job queue, and the limiter in Redis |
| Polling plus webhook | The webhook drops events, so it is only a hint | New NDRs take up to a minute |
| 28 calls a minute, 10 kept free for customers | A bulk sync must not slow a chat | The first sync of 2,000 NDRs takes over two minutes |
| Voice call in the browser with keypad answers | Works live without a telephone provider, and no speech goes to a third party | It is a demonstration of the flow, not a phone call |

## Security
- Console: password login, signed cookie (HttpOnly, SameSite=Strict), login attempts limited.
- Chat links contain 128 random bits. Test-hook conversations cannot be opened as chats.
- Phone numbers are masked in the console, and every log line passes through a masking filter.
- The webhook address holds a secret, and its content is never trusted: we read the NDR from the TMS ourselves.
- Known limits: TMS keys are stored in plain text in the database file, and masking cannot recognise an unknown person's name.
