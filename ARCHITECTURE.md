# Architecture

A FastAPI app on Vercel, Postgres on Supabase, three static pages. No build step. Vercel may run several copies at once and stops them between requests, so everything the copies must agree on is in Postgres.

```mermaid
flowchart LR
  TMS[(TMS sandbox)]
  Cron[Supabase scheduler<br/>every minute]
  subgraph App [Vercel, any number of copies]
    W[worker.py<br/>short ticks: feed, reminders, calls]
    A[agent.py<br/>state machine]
    N[nlu.py<br/>rules, 4 languages]
    L[llm.py<br/>masked second reader]
    R[replies.py<br/>fixed sentences]
    O[outbox.py<br/>saved writes]
    C[tms.py<br/>rate limit, retries]
  end
  DB[(Postgres<br/>data, locks, rate limit)]
  Cron --> W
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
1. `on_message` takes the lock for this shipment, so two quick replies cannot both act, even on two copies of the app.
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

## Many copies, no memory of their own
| Need | How (`app/shared.py`, `app/worker.py`) |
|---|---|
| One message at a time per shipment | A row in `locks` with a 20 second lease, renewed every 5 seconds. If a copy crashes, the lease runs out and the next one continues. Even then a write is safe, because its key is in the outbox |
| 28 TMS calls a minute per key | A row per key in `rate_limits`. One `UPDATE` checks and counts, so two copies cannot both take the last place. The database's clock decides |
| Background work | The scheduler calls `/api/jobs/tick` every minute, and every 10 seconds while a write is waiting. A tick reads at most 8 pages and saves its place, so it can be cut off anywhere |
| Nobody forgotten | New customers are found by asking the database who has no conversation yet, not from a list in memory |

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
| `locks`, `rate_limits`, `job_state` | What the copies share: who holds a shipment, calls made, where the jobs stopped |

## Trade-offs
| Choice | Why | Cost |
|---|---|---|
| Rules first, model second | STOP must always work, addresses must stay here, and it is free and instant | New phrasings need new rules. The held-out eval sets measure this |
| Fixed replies, not generated ones | A template cannot promise a refund or invent a delivery date | Less natural small talk |
| Always confirm before writing | A wrong re-attempt costs a courier trip | One extra message |
| Vercel and Postgres, no server of our own | Nothing to keep running or patch; copies are added by themselves | Locks and limits cost a database round trip each, and jobs run once a minute. For all 2,000 brands: a real job queue, one feed worker per key, and the limiter in Redis |
| Polling plus webhook | The webhook drops events, so it is only a hint | New NDRs can take about a minute |
| 28 calls a minute, 10 kept free for customers | A bulk sync must not slow a chat | The first sync of 2,000 NDRs takes over two minutes |
| Voice call in the browser with keypad answers | Works live without a telephone provider, and no speech goes to a third party | It is a demonstration of the flow, not a phone call |

## Security
- Console: password login, signed cookie (HttpOnly, SameSite=Strict), login attempts limited.
- The app has its own database role and a schema that Supabase's public API does not expose.
- The scheduler's address needs a secret header.
- Chat links contain 128 random bits. Test-hook conversations cannot be opened as chats.
- Phone numbers are masked in the console, and every log line passes through a masking filter.
- The webhook address holds a secret, and its content is never trusted: we read the NDR from the TMS ourselves.
- Known limits: TMS keys are stored in plain text in the database, and masking cannot recognise an unknown person's name.
