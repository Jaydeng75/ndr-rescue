# Discovery note: NDR rescue pilot

Sources: the client brief, the kick-off call, 2,000 NDR events, 300 sample conversations, and probing the TMS sandbox.

## Who is involved
| Person | What they need |
|---|---|
| Customer (English, Hinglish, Hindi or Tamil) | A quick fix in their own language, and silence after STOP |
| NDR desk, 40 people in Gurugram (Fatima) | Every conversation on one screen, only the hard cases to handle |
| Ops head (Ritu) | Fewer returns, a cost per rescue she can defend to finance |
| TMS team (Karan) | A client that respects 30 calls a minute and never double-books |
| Couriers | One correct next attempt per parcel |
| Brands and Legal | No promises on their behalf, no personal data in third-party AI logs |

## What happens today
A delivery fails. The shipment reaches a spreadsheet, and an agent phones the customer. They reach about 35%, usually after the courier has marked the parcel for return. A return costs the brand ₹150 to ₹200.

**The real problem is time, not talk.** 38% of the sample events are "customer not reachable", and most of those customers only need to name a slot. The desk spends its hours on calls that a message could settle within minutes.

## What the events say
| Failure reason | Share | What fixes it |
|---|---|---|
| Not reachable | 38% | A new slot |
| Address issue | 23% | House number, landmark, checked pincode |
| Asked for later | 14% | A new slot |
| Refused or "not ordered" | 13% | Confirm once, then return |
| Cash not ready | 12% | Payment link or a new slot |

## Success metrics
| Metric | Today | Target in 4 weeks | How we measure it |
|---|---|---|---|
| RTO rate on pilot brands | 31% | below 24% | Returned ÷ shipped, against brands outside the pilot |
| Re-attempt success | not known | above 70% | Delivered ÷ re-attempts booked by the agent |
| Time to resolve (median) | not known | under 2 hours | First message to TMS write |
| First contact | often after RTO marking | within 30 minutes | Failed attempt to first message |
| Cost per rescue | not known | under ₹10 | Messages plus model cost ÷ rescued |
| Double bookings, messages after STOP | – | 0 | Counted from the TMS timeline and our message log |

"Rescued" in the console means the fix was written to the TMS. It only becomes a real rescue when the parcel is delivered, and the sandbox has no delivery results. In week 1 we would join it with courier scans.

## In scope
- Contact on chat, in four languages, for all five failure reasons.
- New slot, corrected address with pincode check, switch to prepaid, confirmed return.
- One reminder, then a voice call if the brand allows it, then the desk.
- Console with takeover, timeline, metrics and settings per brand.

## Out of scope, and why
- **Real WhatsApp delivery.** It needs a verified business account and approved templates, which take longer than five days. The web chat uses the same agent, so only the channel changes.
- **Refunds, discounts, complaints about goods.** These belong to the brand. The agent declines and offers a new attempt or a return.
- **Courier route planning.** We write the slot, and the courier app decides the route.
- **Predicting which orders will fail.** Useful, but it needs delivery history we do not have.

## Risks
| Risk | What we do |
|---|---|
| The TMS loses an answer and we book twice | Save the write first, repeat it with the same Idempotency-Key |
| The TMS is down for a while | The customer is told it is being saved; the write goes out later; "booked" is only said after the TMS accepts |
| The agent misreads a customer | Nothing is written until the customer confirms the plan; three unclear messages go to the desk |
| The agent promises money | It can only send fixed sentences. Desk messages are checked for promises too |
| Personal data reaches an AI provider | Rules read addresses on our server. The model, when switched on, only gets a masked copy |
| Customers do not trust an unknown sender | Brand, item and first name in the first message. Verified sender name in the real rollout |

## Questions for the client
1. May we message at night? The 30-minute goal and quiet hours conflict for evening failures.
2. Does STOP cover one parcel or the person? We assume the person, by phone number. Legal should confirm.
3. After a customer switches to prepaid, how long do we hold the parcel for payment?
4. The TMS accepts a new attempt after a confirmed return. Is that intended? We send such cases to the desk.
