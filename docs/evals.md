# Evals

`python -m evals.run` plays customers against the agent and compares the final TMS state with the expected outcome: the right write, only that write, written once, and a reply in the customer's script.

## Results
| Set | Cases | First run | Now | With a failing TMS (`--chaos`) |
|---|---|---|---|---|
| Client samples | 300 (136 distinct) | 294 read correctly by the first version of the rules | 300 | 300 |
| Held-out A, written for this project | 79 | **76 (96.2%)** | 79 | 79 |
| Held-out B, written after fixing A | 57 | **55 (96.5%)** | 57 | 57 |

**The "first run" column is the honest one.** The samples repeat a few templates, so 100% there says little. Sets A and B were scored before any fix for them, and about 96% is what we expect on new messages of this kind. Both sets were written by the same author as the rules, so real customers will be harder.

`--chaos` makes 20% of calls fail and loses the answer of 30% of writes.

Live run on 25 December 2026 through the test hooks, against the real sandbox: 77 of 77 conversations.

## What the failures taught us
| Case | Problem | Fix |
|---|---|---|
| A023 | Tamil "காலையில" (in the morning) was not recognised with its ending | Accept endings on Tamil time words |
| A037 | "My number is 98…" became part of the address | Remove phone numbers together with their lead-in |
| A046 | "Yes, return it" asked for the same confirmation again | Repeating the wish counts as yes |
| B022, B027 | "Yes" at the confirmation step was saved as the landmark | Read an answer as an address part only while we are asking for one |

## Cost per rescue
Every message we send is charged at ₹0.171 (₹0.145 plus GST), plus model tokens. Some replies may be free on WhatsApp, so this is an upper bound. The console shows the current figure under Results.
