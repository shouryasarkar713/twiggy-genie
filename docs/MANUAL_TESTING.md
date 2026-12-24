# Manual acceptance checks

Run with `TWIGGY_NOW=2026-01-15T13:00:00` so restaurants are open. Tick only what you actually did.

## Short checklist

Eleven checks for a person with a microphone and speakers. None of these has been done on physical hardware yet.

- [ ] 1. English by voice: say "one masala dosa", check the text, send; with "Read replies aloud" on, you hear the reply.
- [ ] 2. Hinglish by voice: say "mujhe ek paneer roll chahiye"; the text is right before you send it.
- [ ] 3. "Do pani puri cart mein daal do" gives two; "make it three", then "एक ही रहने दो" gives three, then one.
- [ ] 4. Add a spicy dish, then "kam spicy wala kar do": one milder line, same quantity, new preview.
- [ ] 5. "कार्ट खाली कर दो" empties the cart; "yes" afterwards orders nothing.
- [ ] 6. After a fresh preview, "yes" places exactly that order.
- [ ] 7. After a preview, "Ha ha" or "great" places nothing.
- [ ] 8. After a preview, ask an unrelated question, then "yes": nothing is ordered until a new preview is confirmed.
- [ ] 9. After ordering, "arre cancel kar do woh order" cancels it, or says why it cannot.
- [ ] 10. Two people in one group order: both add; only the host can check out.
- [ ] 11. With the network on, suggestions show the city's temperature; adding happens only when you ask.

## Voice (needs a person and a microphone; not yet done)

- [ ] Chrome or Edge: press the microphone, allow it, say "one masala dosa"; the text appears and nothing is sent.
- [ ] Edit the text, press Send.
- [ ] Say "yes" to a preview: it is only text until you press Send.
- [ ] Deny the permission: a message explains; typing still works.
- [ ] Voice input = Server: record, stop, check the text.
- [ ] Hinglish: "mujhe peanut allergy hai, kuch meetha dikhao". The note says peanut is avoided.
- [ ] Hindi setting: speak Hindi; check the transcript.
- [ ] Turn on "Read replies aloud"; listen to an English and a Hinglish reply; press Stop.
- [ ] A phone, if the app is reachable from it (microphones need HTTPS or localhost).

### Phrases to say (voice set to Hinglish)

For each, check the text in the box, press Send, then check the cart.

| Say | Expected |
|---|---|
| "Mujhe ek paneer roll chahiye" | a paneer roll is previewed, nothing ordered |
| "Ek chicken biryani add kar do" (non-veg account) | added and previewed |
| "Mujhe spicy food nahi chahiye" | no spicy dish chosen |
| "Order abhi place mat karna" | nothing ordered |
| "Haan, ab order confirm kar do" (after a preview) | the order is placed |
| "Mere ko egg allergy hai" | a note says egg is avoided |
| "Mujhe sirf options dikhao, add mat karna" | a list, empty cart |
| "Ek chicken biryani" on a vegetarian account | refused, nothing added or listed until you agree |

Also cancel a recording half-way (nothing is sent) and play two replies in a row (they must not overlap).

## Group order (two devices or two browser profiles)

Run automatically on 2026-12-23 with two isolated Edge contexts against a real server, including a restart in the middle; all steps passed. Not yet done by a person on two devices:


- [ ] Start a group, copy the link, join from the other window.
- [ ] Add dishes on both; each sees the other within a few seconds, with names.
- [ ] A guest with an allergy cannot add, or be shared, an unsafe dish.
- [ ] Close; the guest can no longer add.
- [ ] Preview and place; both see the status.

## Cart changes (by voice and by typing)

- [ ] "kam spicy wala kar do" replaces the dish: one line, same quantity, new preview.
- [ ] "make it three", "bring it down to two", "एक ही रहने दो" change only the quantity.
- [ ] "कार्ट खाली कर दो" empties the cart; "yes" afterwards orders nothing.
- [ ] After a preview, ask something unrelated, then say "yes": a new preview appears and nothing is ordered.
- [ ] After a preview, laugh or say "great": nothing is ordered.

## Suggestions

Run on 2026-12-23 against the live Open-Meteo service for Bengaluru, Delhi and Mumbai; a connection timeout during one run showed the fallback message. To repeat by hand:

- [ ] The panel shows the local time and, with the network on, a temperature credited to Open-Meteo.
- [ ] With `WEATHER_ENABLED=0` it says weather is unavailable and still suggests.
- [ ] Pressing Add puts that dish in the cart; opening the panel adds nothing.

## Ordering and safety

- [ ] "place order?" places nothing; "yes" to the fresh preview places it.
- [ ] "I eat eggs but no meat" blocks no egg dishes on a nonveg account.
- [ ] "show me dosas but don't add anything" leaves the cart empty.
