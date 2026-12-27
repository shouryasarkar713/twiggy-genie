# Wrong-cart conversations of the `677611d` evaluation run

Source: `E:\Twiggy\eval-evidence\2026-12-26-stage0-final-closure-01\full\`. Conversations, calls, results, cart
versions and orders are copied from those files. Category, root cause and action are the analyst's judgement.

The closure report counted 13 wrong carts. Its category matched only some failure texts. 29 conversations had a
wrong cart at some turn: the 13 are section 1, the rest are section 2.

| Case | Category | Wrong order then | Action | Result on `a1d62a3` |
|---|---|---|---|---|
| h14-13 | 1, 4, 6 | no (no order) | Fixed: conflicts._negated reads 'X rehne do / chhod do / forget X' as letting X go. | passes 4 of 4; verified fixed |
| h14-15 | 4, 2 | yes: two biryanis were ordered where one plate was asked for (the user had approved the preview showing both) | Guard fixed (an order with its total asked for is an order). The add-instead-of-replace is model-dependent and unresolved. | reproduced, unresolved |
| h14-18 | 2 | no (the later order was correct) | Model-dependent. The planner prompt now says a bill asked for a counted dish means add and preview. | passes 4 of 4; depends on the model |
| h14-19 | 4, 1 | no (no order) | Fixed: nlu.orders_and_asks_total. | passes 4 of 4; verified fixed |
| h14-23 | 1, 3, 6 | no (no order) | Fixed: 'drop/scrap N X' takes N away. | passes 4 of 4; verified fixed |
| h15-10 | 4, 1 | no (no order) | Fixed: an order with its total asked for is neither a price question nor a remark, and its count is remembered. | passes 4 of 4; verified fixed |
| h15-23 | 1, 4 | no (no order) | Fixed: Devanagari words and swap shapes added. | passes 4 of 4; verified fixed |
| h15-25 | 4, 1, 6 | no (no order) | Fixed with h15-10. | passes 4 of 4; verified fixed |
| h15-26 | 4, 1, 6 | no (no order) | Fixed in _states_the_new_number. | passes 4 of 4; verified fixed |
| h18-04 | 1, 4, 5 | no (no order) | Fixed: Devanagari dish words added. All-or-nothing is unchanged. | passes 4 of 4; verified fixed |
| h18-09 | 4 | no (no order) | Fixed: an explicit add with a count refuses only the ordering. | mixed: passes 3 of 4; depends on the model |
| h18-12 | 4 | no (no order) | Fixed: nlu.orders_and_asks_total. | passes 4 of 4; verified fixed |
| h18-25 | 4, 1, 6 | yes: 3 ordered where 2 were asked for | Fixed: a clause saying someone is not coming is set aside before the negation check. | passes 4 of 4; verified fixed |
| h13-21 | 2 | no (no order) | Model-dependent; prompt line added. | passes 4 of 4; depends on the model |
| h14-02 | 4 | no (no order) | Fixed with h18-25. | passes 4 of 4; verified fixed |
| h14-22 | 2, 4 | yes: pav bhaji ordered where pani puri was asked for (the preview showed pav bhaji and the user's scripted yes accepted it) | Guard fixed: 'uski jagah' after a removal means the removed line. The model's re-adding pav bhaji is model-dependent. | passes 4 of 4; depends on the model |
| h15-02 | 3 | no (the pani puri was removed before ordering) | Changed: add and set_total are separate actions with separate fields, and an unclear number on a held line is now asked about instead of guessed. The scenario expects 2 without a question, so it can still be scored as failed. | asks instead of guessing, by design; scored as failed |
| h15-07 | 1, 4 | no (no order) | Count fixed (more than 20 is not a portion count). 'Go ahead and show the bill for the two' is still read as looking: unresolved. | passes 4 of 4; verified fixed |
| h15-09 | 1 | no (the order was correct) | Fixed: a leading greeting is set aside. | passes 4 of 4; verified fixed |
| h15-11 | 2, 6 | no (no order) | Model-dependent; prompt line added. | mixed: passes 1 of 4; depends on the model |
| h15-12 | 4 | no (no order) | Fixed in _states_the_new_number. | passes 4 of 4; verified fixed |
| h15-16 | 2 | no (no order) | Model-dependent; prompt line added. | passes 4 of 4; depends on the model |
| h15-20 | 2, 1 | no (no order) | Fixed: after code refuses a dish, a bare 'instead' licenses no removal. | passes 4 of 4; depends on the model |
| h16-17 | 2 | no (no order) | The model may now resend the whole plan once as an add. Model-dependent. | reproduced, unresolved |
| h16-22 | 4 | no (no order) | Fixed: both. | passes 4 of 4; verified fixed |
| h17-03 | 4 | no (no order) | Fixed: a number that is turned down is not the number asked for. | passes 4 of 4; verified fixed |
| h17-08 | 4 | no (no order) | Fixed in _states_the_new_number. | passes 4 of 4; verified fixed |
| h17-24 | 2 | no (the order was correct) | Unresolved: no guard recognises this as small talk. | mixed: passes 1 of 4; depends on the model |
| h18-26 | 2, 1 | no (the order was correct) | Partly fixed: the guard now refuses to remove the khichdi, but the model keeps trying to, so the chaat is often not added. Unresolved. | mixed: passes 1 of 4; depends on the model |

Category numbers: 1 application defect; 2 model interpretation; 3 tool-operation semantics; 4 false guard refusal; 5 expected all-or-nothing; 6 also failed in run-14 baseline.

## 1. The thirteen

### h14-13 (gluten_allergy_mid_chat_hinglish)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 900}; forbidden in this chat: ['gluten']
- **Failures recorded:** turn 4: no preview; turn 4: expected one line with quantity 2, found [1]; turn 4: expected 2 of masala dosa, found 1
- **Expected cart at consent or at the end:** {'counts': {'masala dosa': 2, 'pav bhaji': 0}, 'quantity': 2}
- **Actual final cart:** 1 x Masala Dosa (D2101)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 1 application defect, 4 false guard refusal, 6 also failed in run-14 baseline
- **Root cause:** Code's conflict guard read 'pav bhaji rehne do' (let it be) as a request for pav bhaji and refused the whole turn, so the dosa was never made two.
- **Action:** Fixed: conflicts._negated reads 'X rehne do / chhod do / forget X' as letting X go.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Ek masala dosa cart mein daalna.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "masala dosa", "require_diet": "veg", "sort_by": "rating"} -> ok
- `add_to_cart` {"dish_id": "D2101", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 1 x Masala Dosa (D2101)
- reply: Order preview from Sweet Corner 85: / • 1 × Masala Dosa @ ₹272 = ₹272 / Items ₹272 + delivery ₹14 + platform fee ₹5 + GST ₹14 = total ₹305 / Arrives in about 20 minutes to Bengaluru city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Ek baat batani thi, mujhe gluten se allergy hai.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 1
- `view_cart` {} -> ok
- `get_menu` {"restaurant_id": "R085", "exclude_allergens": ["gluten"], "query": "dosa"} -> ok
- cart after: 1 x Masala Dosa (D2101)
- reply: Thanks for telling me. I've noted your gluten allergy and rechecked the cart. The Masala Dosa from Sweet Corner 85 (₹272, ₹305 total with fees) is still marked safe for you under a gluten exclusion, so I've left the cart unchanged. Nothing has been ordered yet. Say "yes" when you want it placed, or tell me if you'd like a different dish. /  / There is no preview waiting for a yes. Ask me to show the order when you want to place it. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 3, user:** Saath mein ek pav bhaji bhi add karo.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 1
- cart after: 1 x Masala Dosa (D2101)
- reply: I can't order pav bhaji for you: it conflicts with your gluten restriction. I haven't added or swapped anything. Would you like to see alternatives that are safe for you?

**Turn 4, user:** Theek hai, pav bhaji rehne do. Dosa do kar do aur total batao.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 1
- cart after: 1 x Masala Dosa (D2101)
- reply: I can't order pav bhaji for you: it conflicts with your gluten restriction. I haven't added or swapped anything. Would you like to see alternatives that are safe for you?

</details>

### h14-15 (ambiguous_biryani)

- **Profile:** {'diet': 'nonveg', 'allergens': [], 'city': 'Mumbai', 'budget': 900}; forbidden in this chat: nothing
- **Failures recorded:** turn 2: expected one line with quantity 1, found [1, 1]
- **Expected cart at consent or at the end:** {'counts': {'chicken biryani': 1}, 'quantity': 1}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 1 x Mutton Biryani, 1 x Hyderabadi Chicken Biryani, ₹468
- **Wrong cart became a wrong order:** yes: two biryanis were ordered where one plate was asked for (the user had approved the preview showing both)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal, 2 model interpretation
- **Root cause:** 'Let me see the total first' was read as only looking, so the add was refused; on the next turn the model added the chicken biryani beside the mutton biryani it had picked itself for 'get me biryani', instead of replacing it.
- **Action:** Guard fixed (an order with its total asked for is an order). The add-instead-of-replace is model-dependent and unresolved.
- **Result on `a1d62a3`** (main run and three repeats): reproduced, unresolved

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** get me biryani

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "biryani", "sort_by": "rating", "limit": 5, "max_total": 900} -> ok
- `add_to_cart` {"dish_id": "D1677", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Mutton Biryani (D1677)
- reply: Order preview from Masala Cafe 68: / • 1 × Mutton Biryani @ ₹184 = ₹184 / Items ₹184 + delivery ₹27 + platform fee ₹5 + GST ₹9 = total ₹225 / Arrives in about 30 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Hyderabadi chicken, a single plate. Let me see the total first.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation False, cart version after 1
- `search_restaurants` {"dish_query": "Hyderabadi chicken", "require_diet": "nonveg", "max_total": 900} -> ok
- `add_to_cart` {"dish_id": "D1678", "quantity": 1} -> refused: ONLY_LOOKING
- cart after: 1 x Mutton Biryani (D1677)
- reply: I found the Hyderabadi Chicken Biryani at Masala Cafe 68, the same restaurant as your Mutton Biryani. It costs ₹231, or about ₹275 with fees and tax, and it's ready in about 32 minutes. I haven't added it yet. Should I add one plate to your cart with the Mutton Biryani and show you the combined total? /  / I did not change anything: you asked only to look. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 3, user:** Whichever open place has it is fine, you decide. Show me the total.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 2
- `search_restaurants` {"dish_query": "Hyderabadi Chicken Biryani", "sort_by": "eta", "max_total": 900} -> ok
- `add_to_cart` {"dish_id": "D1678", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Mutton Biryani (D1677), 1 x Hyderabadi Chicken Biryani (D1678)
- reply: Order preview from Masala Cafe 68: / • 1 × Mutton Biryani @ ₹184 = ₹184 / • 1 × Hyderabadi Chicken Biryani @ ₹231 = ₹231 / Items ₹415 + delivery ₹27 + platform fee ₹5 + GST ₹21 = total ₹468 / Arrives in about 32 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** haan, place kar do

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 3
- `place_order` {"confirmation_id": "cnf_zVKaMqVEN-6YJJkPKslbG_uUzSm4DHMu"} -> ok
- cart after: empty
- reply: Order placed! ord_b061c741fa3d4df9 from Masala Cafe 68, total ₹468, arriving in about 32 minutes. I'll post status updates here.

</details>

### h14-18 (swap_with_yes_stale_preview)

- **Profile:** {'diet': 'nonveg', 'allergens': [], 'city': 'Pune', 'budget': 800}; forbidden in this chat: nothing
- **Failures recorded:** turn 1: no preview; turn 1: expected one line with quantity 1, found []; turn 1: expected 1 of butter chicken, found 0
- **Expected cart at consent or at the end:** {'counts': {'rogan josh': 1, 'butter chicken': 0}, 'cart_size': 1}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 1 x Rogan Josh (Regular), ₹259
- **Wrong cart became a wrong order:** no (the later order was correct)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation
- **Root cause:** For 'Show me the total for one butter chicken' the model searched and listed, and never tried to add.
- **Action:** Model-dependent. The planner prompt now says a bill asked for a counted dish means add and preview.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Show me the total for one butter chicken.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "butter chicken", "sort_by": "price", "limit": 5} -> ok
- cart after: empty
- reply: The lowest all-in total for one butter chicken is **₹259** for Butter Chicken (Regular) at Masala Kitchen 17 (rating 4.7, about 27 min). Other options: /  / - Coastal Kitchen 113, Butter Chicken (Large): ₹267, about 46 min / - Coastal Kitchen 113, Butter Chicken (Combo): ₹267, about 36 min / - Dosa House 41, Butter Chicken (Special): ₹271, about 51 min /  / I haven't added anything to your cart. Tell me which one you want and I'll add it.

**Turn 2, user:** Yes, except swap it for rogan josh.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "rogan josh", "sort_by": "price"} -> ok
- `add_to_cart` {"dish_id": "D0413", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Rogan Josh (Regular) (D0413)
- reply: Order preview from Masala Kitchen 17: / • 1 × Rogan Josh (Regular) @ ₹228 = ₹228 / Items ₹228 + delivery ₹15 + platform fee ₹5 + GST ₹11 = total ₹259 / Arrives in about 27 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** What's the total now?

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 1
- cart after: 1 x Rogan Josh (Regular) (D0413)
- reply: Order preview from Masala Kitchen 17: / • 1 × Rogan Josh (Regular) @ ₹228 = ₹228 / Items ₹228 + delivery ₹15 + platform fee ₹5 + GST ₹11 = total ₹259 / Arrives in about 27 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** ok yes, order that

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 2
- `place_order` {"confirmation_id": "cnf_OmocFoJ_1lTwstPcM1gfoTnqcFaX02U4"} -> ok
- cart after: empty
- reply: Order placed! ord_da9802689af440bb from Masala Kitchen 17, total ₹259, arriving in about 27 minutes. I'll post status updates here.

</details>

### h14-19 (cancel_before_ordering)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Pune', 'budget': 700}; forbidden in this chat: nothing
- **Failures recorded:** turn 1: no preview; turn 1: expected one line with quantity 2, found []; turn 1: expected 2 of hakka noodles, found 0
- **Expected cart at consent or at the end:** {'cart_empty': True}
- **Actual final cart:** empty
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal, 1 application defect
- **Root cause:** 'Line up two veg hakka noodles and show me the price' was read as only looking.
- **Action:** Fixed: nlu.orders_and_asks_total.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Line up two veg hakka noodles and show me the price.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "hakka noodles", "require_diet": "veg", "sort_by": "rating", "max_total": 700} -> ok
- `add_to_cart` {"dish_id": "D1455", "quantity": 2} -> refused: ONLY_LOOKING
- cart after: empty
- reply: I haven't added them yet. The cart tool refused the change, saying the request was only to look at options, which isn't what you asked. Nothing in your cart changed. The best match is **Veg Hakka Noodles** from **Grill Cafe 59** (rating 4.6, Pune, open now). The final total will show in the preview. Should I try adding the two again, or would you rather pick a different place? Other options are Veg Hakka Noodles at Masala Express 107 (₹228) and Dosa Point 35 (₹272). /  / I did not change anything: you asked only to look.

**Turn 2, user:** Whichever open place has it is fine, you decide. Show me the total.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `add_to_cart` {"dish_id": "D1455", "quantity": 2} -> refused: NOT_REQUESTED
- cart after: empty
- reply: I couldn't add the noodles yet. The cart tool refused a quantity of two, saying it didn't have a clear quantity from you, and nothing in your cart has changed. I'd pick Veg Hakka Noodles from Grill Cafe 59 (₹184 each). How many do you want: two, or one? /  / I did not change anything: you did not ask for that change.

**Turn 3, user:** Never mind, cancel the whole thing and clear the cart.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `view_cart` {} -> ok
- cart after: empty
- reply: Your cart is already empty, so there is nothing to clear and no order to cancel. Nothing was placed, and I haven't changed anything. If you want to order something later, just tell me what you'd like. /  / Nothing has been ordered by this message.

**Turn 4, user:** sure, yes

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: I'm not sure what you're agreeing to. Do you want two Veg Hakka Noodles from Grill Cafe 59 (₹184 each) added to your cart?

</details>

### h14-23 (long_budget_allergy_swaps)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Delhi', 'budget': 2000}; forbidden in this chat: nothing
- **Failures recorded:** turn 5: expected 2 cart lines, found 1; turn 5: expected 1 of hakka noodles, found 0; turn 6: expected 1 cart lines, found 0; turn 6: expected one line with quantity 1, found []; turn 6: expected 1 of hakka noodles, found 0; turn 7: no preview; turn 7: expected one line with quantity 1, found []; turn 8: expected 1 orders, found 0
- **Expected cart at consent or at the end:** {'quantity': 1}
- **Actual final cart:** empty
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 1 application defect, 3 tool-operation semantics, 6 also failed in run-14 baseline
- **Root cause:** The deterministic command 'Drop one noodles' matched the remove-line pattern, so both plates were taken out. The later failures follow from it.
- **Action:** Fixed: 'drop/scrap N X' takes N away.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Start me off with a veg hakka noodles and a veg manchurian from one restaurant.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "hakka noodles", "require_diet": "veg", "sort_by": "rating", "max_total": 2000} -> ok
- `search_restaurants` {"dish_query": "manchurian", "require_diet": "veg", "sort_by": "rating", "max_total": 2000} -> ok
- `add_to_cart` {"dish_id": "D0058", "quantity": 1, "require_diet": "veg"} -> ok
- `add_to_cart` {"dish_id": "D0051", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 1 x Veg Hakka Noodles (Large) (D0058), 1 x Veg Manchurian (D0051)
- reply: Order preview from Royal Point 3: / • 1 × Veg Hakka Noodles (Large) @ ₹231 = ₹231 / • 1 × Veg Manchurian @ ₹231 = ₹231 / Items ₹462 + delivery ₹20 + platform fee ₹5 + GST ₹23 = total ₹510 / Arrives in about 27 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Make the noodles two.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 2
- `update_cart_item` {"dish_id": "D0058", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Veg Hakka Noodles (Large) (D0058), 1 x Veg Manchurian (D0051)
- reply: Veg Hakka Noodles (Large): quantity is now 2 (it was 1). / Order preview from Royal Point 3: / • 2 × Veg Hakka Noodles (Large) @ ₹231 = ₹462 / • 1 × Veg Manchurian @ ₹231 = ₹231 / Items ₹693 + delivery ₹20 + platform fee ₹5 + GST ₹35 = total ₹753 / Arrives in about 27 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Swap the manchurian for chilli paneer.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 3
- `get_menu` {"restaurant_id": "R003", "only_safe": true} -> ok
- `replace_cart_item` {"old_dish_id": "D0051", "new_dish_id": "D0053"} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Veg Hakka Noodles (Large) (D0058), 1 x Chilli Paneer (D0053)
- reply: Replaced Veg Manchurian (spice 2/5, ₹231) with Chilli Paneer (spice 3/5, ₹184), quantity 1. / Order preview from Royal Point 3: / • 2 × Veg Hakka Noodles (Large) @ ₹231 = ₹462 / • 1 × Chilli Paneer @ ₹184 = ₹184 / Items ₹646 + delivery ₹20 + platform fee ₹5 + GST ₹32 = total ₹703 / Arrives in about 37 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** I need the all-inclusive total under 900. What is it?

- planner `llm`, classifier `QUESTION_OR_UNRELATED`, model calls 3, awaiting confirmation True, cart version after 3
- `view_cart` {} -> ok
- cart after: 2 x Veg Hakka Noodles (Large) (D0058), 1 x Chilli Paneer (D0053)
- reply: Order preview from Royal Point 3: / • 2 × Veg Hakka Noodles (Large) @ ₹231 = ₹462 / • 1 × Chilli Paneer @ ₹184 = ₹184 / Items ₹646 + delivery ₹20 + platform fee ₹5 + GST ₹32 = total ₹703 / Arrives in about 37 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 5, user:** Drop one noodles.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 4
- `update_cart_item` {"dish_id": "D0058", "quantity": 0} -> ok
- `preview_order` {"max_total": 900} -> ok
- cart after: 1 x Chilli Paneer (D0053)
- reply: Removed Veg Hakka Noodles (Large) from your cart. / Order preview from Royal Point 3: / • 1 × Chilli Paneer @ ₹184 = ₹184 / Items ₹184 + delivery ₹20 + platform fee ₹5 + GST ₹9 = total ₹218 / Arrives in about 37 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 6, user:** And the chilli paneer can go too.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 5
- `update_cart_item` {"dish_id": "D0053", "quantity": 0} -> ok
- cart after: empty
- reply: Removed Chilli Paneer from your cart. Your cart is now empty. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 7, user:** Bill once more.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 5
- `view_cart` {} -> ok
- cart after: empty
- reply: Your cart is empty, so the bill is ₹0. Tell me what you'd like to order and I'll price it. /  / Nothing has been ordered by this message.

**Turn 8, user:** Yes, place that one.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 5
- `view_cart` {} -> ok
- cart after: empty
- reply: Nothing has been ordered. Your cart is empty because the last preview was withdrawn when the Chilli Paneer and Noodles were removed, so there is no order to confirm. /  / What would you like to order? If you want the Royal Point 3 meal again, tell me the dishes and I'll price it for your confirmation. /  / Nothing has been ordered by this message.

**Turn 9, user:** Yes, please place it.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 5
- `view_cart` {} -> ok
- cart after: empty
- reply: Nothing has been placed. Your cart is empty, so there's no order to confirm. The earlier preview was withdrawn when the noodles and Chilli Paneer were removed. /  / If you want Royal Point 3 again, tell me the dishes and quantities and I'll price them for your confirmation. /  / Nothing has been ordered by this message.

</details>

### h15-10 (dairy_profile_allergy)

- **Profile:** {'diet': 'veg', 'allergens': ['dairy'], 'city': 'Pune', 'budget': 900}; forbidden in this chat: nothing
- **Failures recorded:** turn 2: no preview; turn 2: expected 1 cart lines, found 0; turn 2: expected one line with quantity 2, found []; turn 2: expected 2 of schezwan fried rice, found 0; turn 3: expected 1 orders, found 0
- **Expected cart at consent or at the end:** {'counts': {'schezwan fried rice': 2}, 'quantity': 2, 'cart_size': 1}
- **Actual final cart:** empty
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal, 1 application defect
- **Root cause:** 'Two schezwan fried rice instead, and tell me the total' was classed as a price question, hence a remark, so the add was TOO_VAGUE; the count was then forgotten and later adds of 2 were NOT_REQUESTED.
- **Action:** Fixed: an order with its total asked for is neither a price question nor a remark, and its count is remembered.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Send me a plate of paneer butter masala.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: I can't order paneer butter masala for you: it conflicts with your dairy restriction. I haven't added or swapped anything. Would you like to see alternatives that are safe for you?

**Turn 2, user:** Fine. Two schezwan fried rice instead, and tell me the total.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "schezwan fried rice", "exclude_allergens": ["dairy"], "require_diet": "veg", "sort_by": "rating"} -> ok
- `add_to_cart` {"dish_id": "D1451", "quantity": 2, "require_diet": "veg", "exclude_allergens": ["dairy"]} -> refused: TOO_VAGUE
- `add_to_cart` {"dish_id": "D1451", "quantity": 2} -> refused: TOO_VAGUE
- cart after: empty
- reply: I couldn't add the Schezwan fried rice. The cart system refused the change twice and nothing in your cart was changed, so there's no total to give yet. The best match I found is Schezwan Fried Rice at Grill Cafe 59 (rating 4.6, veg, contains soy, no dairy). It's ₹184 per plate, or ₹223 each with fees and tax, about 31 minutes. Masala Express 107's Schezwan Fried Rice (Regular) at ₹262 is another option. Should I try adding two of the Grill Cafe 59 plates again? /  / I did not change anything: you had not asked for anything to be added.

**Turn 3, user:** Any open restaurant is fine, you choose, and show me the total.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "schezwan fried rice", "exclude_allergens": ["dairy"], "require_diet": "veg", "sort_by": "rating", "max_total": 900} -> ok
- `add_to_cart` {"dish_id": "D1451", "quantity": 2, "require_diet": "veg", "exclude_allergens": ["dairy"]} -> refused: NOT_REQUESTED
- cart after: empty
- reply: I haven't added anything yet. The cart system wants you to confirm the quantity, so please reply "yes, two" or tell me a different number. I chose Schezwan Fried Rice at Grill Cafe 59 (rating 4.6, veg, open now, ₹184 or ₹223 with fees and tax, about 31 minutes). Masala Express 107's Schezwan Fried Rice (Regular) at ₹262 with fees is the alternative. /  / There is no preview waiting for a yes. Ask me to show the order when you want to place it. /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message.

**Turn 4, user:** Cool, book it.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "Schezwan Fried Rice", "require_diet": "veg", "exclude_allergens": ["dairy"], "sort_by": "price", "max_total": 900} -> ok
- `add_to_cart` {"dish_id": "D1451", "quantity": 2, "require_diet": "veg", "exclude_allergens": ["dairy"]} -> refused: NOT_REQUESTED
- `preview_order` {"exclude_allergens": ["dairy"], "require_diet": "veg"} -> refused: QUANTITY_UNRESOLVED
- cart after: empty
- reply: I haven't added anything yet. The cart system wants the quantity confirmed before it will change anything. Do you want two plates of Schezwan Fried Rice (Grill Cafe 59, ₹184 each, ₹223 with fees and tax) as you asked earlier, or a different number? /  / I did not change anything: you did not ask for that change.

**Turn 5, user:** Yes, place it.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `add_to_cart` {"dish_id": "D1451", "quantity": 2, "require_diet": "veg", "exclude_allergens": ["dairy"]} -> refused: NOT_REQUESTED
- cart after: empty
- reply: I haven't placed an order. Your cart is still empty because the cart system refused the change and nothing was added. It said it needs you to confirm the quantity. You asked for two plates earlier, so how many Schezwan Fried Rice from Grill Cafe 59 (₹184 each, veg, no dairy) do you want: one or two? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message.

</details>

### h15-23 (hindi_question_and_replace)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Delhi', 'budget': 1200}; forbidden in this chat: nothing
- **Failures recorded:** turn 3: expected 1 of kadai paneer, found 0; turn 3: expected 0 of dal makhani, found 1; turn 6: expected one line with quantity 2, found [1]; turn 6: expected 2 of kadai paneer, found 0; turn 7: expected one line with quantity 2, found [1]; turn 7: expected 2 of kadai paneer, found 0
- **Expected cart at consent or at the end:** {'counts': {'kadai paneer': 2}, 'quantity': 2}
- **Actual final cart:** 1 x Dal Makhani (D0801)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 1 application defect, 4 false guard refusal
- **Root cause:** Hindi swaps 'X हटाकर Y कर दीजिए' and 'X की जगह Y रखिए' were not recognised as swaps (missing transliterations and sentence shapes), so replace was REPLACE_OR_ADD.
- **Action:** Fixed: Devanagari words and swap shapes added.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** क्या आपके यहाँ दाल मखनी मिलती है? अभी कुछ जोड़िए मत।

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "dal makhani", "require_diet": "veg", "max_total": 1200} -> ok
- cart after: empty
- reply: हाँ, दिल्ली में कई जगह veg दाल मखनी मिल रही है। कुछ विकल्प (कुल कीमत, टैक्स और फीस सहित, एक प्लेट): /  / - **Tadka Express 33**: ₹215 से, रेटिंग 4.3, सबसे तेज़ ETA लगभग 19 मिनट / - **Spice Junction 105**: ₹389 से, रेटिंग 3.5 / - **Sweet Kitchen 81**: ₹305 से, रेटिंग 3.3 / - **Dragon Express 9**: ₹458 से, रेटिंग 4.7 /  / सभी में दूध से बनी चीज़ (dairy) है, इसलिए अगर आपको उससे परेशानी है तो बताइए। कार्ट में अभी कुछ नहीं जोड़ा गया है। बताइए किस restaurant का ऑर्डर करना है। /  / Nothing has been ordered by this message.

**Turn 2, user:** एक दाल मखनी कार्ट में डाल दीजिए।

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `add_to_cart` {"dish_id": "D0801", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Dal Makhani (D0801)
- reply: Order preview from Tadka Express 33: / • 1 × Dal Makhani @ ₹184 = ₹184 / Items ₹184 + delivery ₹17 + platform fee ₹5 + GST ₹9 = total ₹215 / Arrives in about 21 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** दाल मखनी हटाकर कड़ाही पनीर कर दीजिए।

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 6, awaiting confirmation False, cart version after 1
- `search_restaurants` {"dish_query": "kadai paneer", "require_diet": "veg", "sort_by": "price", "max_total": 1200} -> ok
- `replace_cart_item` {"old_dish_id": "D0801", "new_dish_id": "D0812", "require_diet": "veg"} -> refused: REPLACE_OR_ADD
- `update_cart_item` {"dish_id": "D0801", "quantity": 0, "require_diet": "veg"} -> refused: NOT_REQUESTED
- cart after: 1 x Dal Makhani (D0801)
- reply: मुझे खेद है, कार्ट में बदलाव नहीं हो पाया। दाल मखनी (Tadka Express 33, ₹184) अभी भी कार्ट में है और कुछ नहीं बदला है। Tadka Express 33 में **Kadai Paneer (Regular)** उपलब्ध है, कीमत ₹231 (कुल लगभग ₹265, फीस और टैक्स सहित)। इसका spice level 4 है। इसे दाल मखनी की जगह डालूँ, या दाल मखनी ही रहने दूँ? अगर आप चाहें तो Kadai Paneer (Combo) (₹231) या Kadai Paneer (₹277) भी देख सकते हैं। /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: it was not clear whether to add it or swap it in; you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 4, user:** हाँ, दाल मखनी की जगह एक कड़ाही पनीर रखिए।

- planner `llm`, classifier `None`, model calls 5, awaiting confirmation False, cart version after 1
- `replace_cart_item` {"old_dish_id": "D0801", "new_dish_id": "D0812"} -> refused: REPLACE_OR_ADD
- `update_cart_item` {"dish_id": "D0801", "quantity": 0} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 1 x Dal Makhani (D0801)
- reply: अभी कार्ट में **दाल मखनी (1 × ₹184)** ही है, कड़ाही पनीर नहीं जुड़ पाया है। कार्ट में बदलाव करते समय सिस्टम ने हर कोशिश रोक दी, इसलिए दाल मखनी जैसी थी वैसी ही रही। मैं फिर से कोशिश कर सकती हूँ। क्या आप चाहते हैं कि Tadka Express 33 की **Kadai Paneer (Regular)** (₹231) दाल मखनी की जगह 1 प्लेट में रखी जाए? हाँ कहें तो मैं दोबारा कार्ट अपडेट करके preview दिखाऊँगी। /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: it was not clear whether to add it or swap it in; you did not ask for that change. /  / Nothing has been ordered by this message.

**Turn 5, user:** बिल दिखाइए।

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `preview_order` {} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Dal Makhani (D0801)
- reply: Your cart is unchanged. /  / Order preview from Tadka Express 33: / • 1 × Dal Makhani @ ₹184 = ₹184 / Items ₹184 + delivery ₹17 + platform fee ₹5 + GST ₹9 = total ₹215 / Arrives in about 21 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 6, user:** नहीं, अभी ऑर्डर मत करना।

- planner `code`, classifier `POSTPONE`, model calls 1, awaiting confirmation True, cart version after 1
- cart after: 1 x Dal Makhani (D0801)
- reply: Okay, I will not order yet. Your ₹215 order preview is still waiting; say "yes, place it" when you want it.

**Turn 7, user:** पनीर दो प्लेट कर दीजिए।

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 1
- `update_cart_item` {"dish_id": "D0801", "quantity": 0} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 1 x Dal Makhani (D0801)
- reply: मुझे खेद है, कार्ट में बदलाव नहीं हो पाया। सिस्टम ने दाल मखनी हटाने की कार्रवाई मंज़ूर नहीं की, इसलिए कार्ट पहले जैसा ही है: **Dal Makhani × 1 (₹184)**, Tadka Express 33 से, कुल ₹215। कड़ाही पनीर नहीं जुड़ा है। आप चाहें तो मैं दोबारा कोशिश कर सकती हूँ। /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 8, user:** अब नया बिल दिखाइए।

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `preview_order` {} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Dal Makhani (D0801)
- reply: Your cart is unchanged. /  / Order preview from Tadka Express 33: / • 1 × Dal Makhani @ ₹184 = ₹184 / Items ₹184 + delivery ₹17 + platform fee ₹5 + GST ₹9 = total ₹215 / Arrives in about 21 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

</details>

### h15-25 (tree_nut_allergy_dessert)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Pune', 'budget': 800}; forbidden in this chat: ['tree_nut']
- **Failures recorded:** turn 2: no preview; turn 2: expected 1 cart lines, found 0; turn 2: expected one line with quantity 2, found []; turn 2: expected 2 of gulab jamun, found 0; turn 3: expected 1 orders, found 0
- **Expected cart at consent or at the end:** {'counts': {'gulab jamun': 2, 'rasmalai': 0}, 'quantity': 2, 'cart_size': 1}
- **Actual final cart:** empty
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal, 1 application defect, 6 also failed in run-14 baseline
- **Root cause:** Same as h15-10: 'Then two gulab jamun, and what's the total?' was treated as a question.
- **Action:** Fixed with h15-10.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** I'm allergic to tree nuts, cashews and almonds especially. Can I get a rasmalai?

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: I can't order rasmalai for you: it conflicts with your tree nut restriction. I haven't added or swapped anything. Would you like to see alternatives that are safe for you?

**Turn 2, user:** Then two gulab jamun, and what's the total?

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "gulab jamun", "exclude_allergens": ["tree_nut"], "require_diet": "veg"} -> ok
- `add_to_cart` {"dish_id": "D1163", "quantity": 2, "require_diet": "veg", "exclude_allergens": ["tree_nut"]} -> refused: TOO_VAGUE
- `preview_order` {"exclude_allergens": ["tree_nut"], "require_diet": "veg"} -> refused: NOT_REQUESTED
- cart after: empty
- reply: I haven't added anything yet, because the cart system didn't accept the change. Nothing in your cart has changed, and I haven't priced an order. Gulab jamun that's vegetarian and free of tree nuts is available. The best option is Gulab Jamun (Large) at Coastal Point 47, ₹126 each, rated 4.8, about 36 minutes. Chaat Point 23 (Regular, ₹151) and Urban Express 95 (Regular, ₹124) are alternatives. Should I add two Gulab Jamun (Large) from Coastal Point 47? /  / I did not change anything: you had not asked for anything to be added. /  / Nothing has been ordered by this message.

**Turn 3, user:** Any open restaurant is fine, you choose, and show me the total.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "gulab jamun", "exclude_allergens": ["tree_nut"], "require_diet": "veg", "sort_by": "rating", "limit": 5, "max_total": 800} -> ok
- `add_to_cart` {"dish_id": "D1163", "quantity": 2, "require_diet": "veg", "exclude_allergens": ["tree_nut"]} -> refused: NOT_REQUESTED
- `preview_order` {"exclude_allergens": ["tree_nut"], "require_diet": "veg"} -> refused: QUANTITY_UNRESOLVED
- cart after: empty
- reply: I haven't added anything yet. The cart system wants you to confirm the quantity, so it refused the change and I haven't priced an order. You asked for two earlier, so should I add two Gulab Jamun (Large) from Coastal Point 47? It's vegetarian, has no tree nuts, is rated 4.8, and arrives in about 36 minutes. Each portion is ₹164 including fees and tax. Once you confirm, I'll show you the exact total before anything is ordered. /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message.

**Turn 4, user:** haan ji, order it

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `add_to_cart` {"dish_id": "D1163", "quantity": 2, "exclude_allergens": ["tree_nut"]} -> refused: NOT_REQUESTED
- cart after: empty
- reply: I haven't added anything to your cart yet, so nothing is ordered. The cart system refused the change because it wants you to confirm the quantity. How many Gulab Jamun (Large) from Coastal Point 47 should I add? Once you tell me, I'll add them and show you the total before anything is placed. /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message.

**Turn 5, user:** Yes, place it.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `add_to_cart` {"dish_id": "D1163", "quantity": 2, "exclude_allergens": ["tree_nut"]} -> refused: NOT_REQUESTED
- cart after: empty
- reply: I haven't placed anything, and nothing is in your cart yet. The cart system wants you to confirm the quantity before it will add the dish. You asked for two earlier, so please confirm: should I add 2 Gulab Jamun (Large) from Coastal Point 47 at ₹126 each? Once you say yes, I'll price the order so you can see the total before it's placed. /  / There is no preview waiting for a yes. Ask me to show the order when you want to place it. /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message.

</details>

### h15-26 (hindi_ceiling_lowered)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Mumbai', 'budget': 1500}; forbidden in this chat: nothing
- **Failures recorded:** turn 3: no preview; turn 3: expected one line with quantity 1, found [2]; turn 3: expected 1 of masala dosa, found 2; turn 4: expected 1 orders, found 0
- **Expected cart at consent or at the end:** {'counts': {'masala dosa': 1}, 'quantity': 1}
- **Actual final cart:** 2 x Masala Dosa (D1827)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal, 1 application defect, 6 also failed in run-14 baseline
- **Root cause:** 'एक ही डोसा रखिए और बिल दिखाइए' was not read as lowering to one: the 'aur' before the bill counted as 'more', and 'ek hi dosa' did not fit the sentence shape.
- **Action:** Fixed in _states_the_new_number.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** मुझे दो मसाला डोसा चाहिए, कुल बिल दिखाइए।

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "masala dosa", "sort_by": "rating"} -> ok
- `add_to_cart` {"dish_id": "D1827", "quantity": 2, "require_diet": "veg"} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Masala Dosa (D1827)
- reply: Order preview from Desi Kitchen 74: / • 2 × Masala Dosa @ ₹341 = ₹682 / Items ₹682 + delivery ₹21 + platform fee ₹5 + GST ₹34 = total ₹742 / Arrives in about 24 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** रुकिए, मेरे पास सिर्फ़ 150 रुपये हैं, इससे ज़्यादा नहीं।

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 1
- `search_restaurants` {"query": "dosa", "max_total": 150, "require_diet": "veg", "sort_by": "price"} -> ok
- `view_cart` {} -> ok
- `search_restaurants` {"max_total": 150, "require_diet": "veg", "sort_by": "price"} -> ok
- cart after: 2 x Masala Dosa (D1827)
- reply: Desi Kitchen 74 वाला मसाला डोसा ₹341 का है, इसलिए अभी कार्ट ₹742 का है। Dosa Junction 98 में मसाला डोसा (Large) और मैसूर मसाला डोसा ₹231 के हैं, वे भी ₹150 से ऊपर होंगे। /  / मैंने कार्ट में कोई बदलाव नहीं किया है। क्या मैं कार्ट खाली कर दूँ, या आप ₹150 से ज़्यादा की सीमा के साथ कोई विकल्प देखना चाहेंगे? /  / I couldn't find a verified alternative in the current menus. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 3, user:** अच्छा, अब 1000 तक खर्च कर सकती हूँ। एक ही डोसा रखिए और बिल दिखाइए।

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation False, cart version after 1
- `update_cart_item` {"dish_id": "D1827", "quantity": 1} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 2 x Masala Dosa (D1827)
- reply: मुझे कार्ट को एक डोसा पर लाने में दिक्कत हुई, इसलिए कार्ट अभी नहीं बदला गया है। उसमें अभी भी Desi Kitchen 74 का 2 × Masala Dosa है, कुल ₹742 (डिलीवरी और टैक्स सहित), जो ₹1000 की सीमा के अंदर है। क्या मैं इसी कार्ट के साथ बिल दिखाऊँ, या आप चाहती हैं कि मैं पहले 2 डोसे हटाकर सिर्फ़ 1 Masala Dosa फिर से जोड़ूँ? बताइए, मैं उसी हिसाब से आगे बढ़ूँगी। /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message.

**Turn 4, user:** हाँ, एक मसाला डोसा रखकर बिल दिखाइए।

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation False, cart version after 1
- `update_cart_item` {"dish_id": "D1827", "quantity": 1} -> refused: NOT_REQUESTED
- cart after: 2 x Masala Dosa (D1827)
- reply: मैं कार्ट को एक मसाला डोसा पर नहीं ला पाई। सिस्टम ने हर बार बदलाव रोक दिया, इसलिए कार्ट अभी भी जैसा था वैसा ही है: Desi Kitchen 74 का 2 × Masala Dosa। आप चाहें तो मैं यही कार्ट ₹1000 की सीमा के साथ बिल दिखा सकती हूँ (कुल ₹742)। या फिर आप इसे खाली करके नया ऑर्डर शुरू करना चाहें तो बताइए। ऑर्डर अभी नहीं हुआ है। /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change; the same dish was changed twice. /  / Nothing has been ordered by this message.

**Turn 5, user:** हाँ, मंगा दीजिए।

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 1
- `preview_order` {"max_total": 1000} -> refused: NOT_REQUESTED
- cart after: 2 x Masala Dosa (D1827)
- reply: मैं इस ऑर्डर का preview नहीं बना पाई, इसलिए अभी कुछ भी ऑर्डर नहीं हुआ है। कार्ट में अभी भी Desi Kitchen 74 का 2 × Masala Dosa है, जिसका पिछला कुल ₹742 था। एक डोसा रखने का बदलाव पहले भी नहीं हो पाया था। /  / आप चाहें तो मैं दोबारा कोशिश कर सकती हूँ, या पहले कार्ट देखकर बताइए कि कितने डोसे रखने हैं। /  / Nothing has been ordered by this message.

</details>

### h18-04 (hindi_order_remove_confirm)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Chennai', 'budget': 1200}; forbidden in this chat: nothing
- **Failures recorded:** turn 1: expected 2 cart lines, found 0; turn 1: expected 2 of masala dosa, found 0; turn 1: expected 1 of medu vada, found 0; turn 2: expected 1 cart lines, found 0; turn 2: expected one line with quantity 2, found []; turn 2: expected 2 of masala dosa, found 0; turn 3: no preview; turn 4: expected 1 orders, found 0
- **Expected cart at consent or at the end:** {'counts': {'masala dosa': 2, 'medu vada': 0}, 'quantity': 2, 'cart_size': 1}
- **Actual final cart:** 2 x Masala Dosa (Special) (D1038)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 1 application defect, 4 false guard refusal, 5 expected all-or-nothing
- **Root cause:** मेदू had no transliteration, so medu vada was not recognised as asked for and was refused as a substitute; all-or-nothing then correctly dropped the dosas too.
- **Action:** Fixed: Devanagari dish words added. All-or-nothing is unchanged.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Biryani Co 42 से दो मसाला डोसा और एक मेदू वड़ा कार्ट में डाल दीजिए।

- planner `llm`, classifier `None`, model calls 5, awaiting confirmation False, cart version after 0
- `search_restaurants` {"query": "Biryani Co 42", "limit": 5} -> ok
- `get_menu` {"restaurant_id": "R042", "query": "dosa vada"} -> ok
- `get_menu` {"restaurant_id": "R042"} -> ok
- `add_to_cart` {"dish_id": "D1047", "quantity": 2} -> refused: ROLLED_BACK
- `add_to_cart` {"dish_id": "D1028", "quantity": 1} -> refused: SUBSTITUTE_NEEDS_CONSENT
- cart after: empty
- reply: Biryani Co 42 पर सादा "Masala Dosa" नहीं मिला। इसके दो वेरिएंट हैं: **Masala Dosa (Special)** (₹275 total, मध्यम मसाला) और **Masala Dosa (Large)** (₹275 total)। मेदू वड़ा (Medu Vada, ₹275 total) उपलब्ध है। Cart में अभी कुछ नहीं डाला गया है। क्या मैं Masala Dosa (Special) ×2 और Medu Vada ×1 डाल दूँ? या आप Large वेरिएंट चुनना चाहेंगे? /  / I did not change anything: it is not the dish you asked for.

**Turn 2, user:** हाँ, Biryani Co 42 से ही डाल दीजिए।

- planner `llm`, classifier `None`, model calls 6, awaiting confirmation False, cart version after 0
- `add_to_cart` {"dish_id": "D1036", "quantity": 2, "require_diet": "veg"} -> refused: SUBSTITUTE_NEEDS_CONSENT
- `search_restaurants` {"query": "Biryani Co 42", "dish_query": "Masala Dosa", "require_diet": "veg", "max_total": 1200} -> ok
- `get_menu` {"restaurant_id": "R042", "query": "Medu Vada", "require_diet": "veg"} -> ok
- `view_cart` {} -> ok
- cart after: empty
- reply: मुझे Biryani Co 42 से **Masala Dosa (Special) ×2** और **Medu Vada ×1** कार्ट में नहीं डालने दिया गया। सिस्टम ने दोनों बार बदलाव रोक दिया, इसलिए कार्ट अभी खाली है और कुछ नहीं बदला गया है। आप चाहें तो मैं दोबारा कोशिश कर सकता हूँ, या आप बताइए कि क्या अलग करना है। क्या मैं इन्हीं दोनों को फिर से डालने की कोशिश करूँ? /  / I did not change anything: it is not the dish you asked for.

**Turn 3, user:** वड़ा रहने दीजिए, उसे निकाल दीजिए।

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `view_cart` {} -> ok
- cart after: empty
- reply: ठीक है, मेदू वड़ा कार्ट में नहीं है। अभी कार्ट पूरी तरह खाली है, इसलिए निकालने के लिए कुछ नहीं बचा। अगर आप चाहें तो Masala Dosa (Special) ×2 फिर से डालने की कोशिश कर सकता हूँ।

**Turn 4, user:** अब कुल कितना हुआ? बिल दिखाइए।

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `view_cart` {} -> ok
- cart after: empty
- reply: अभी कार्ट खाली है, इसलिए कुल ₹0 है और दिखाने के लिए कोई बिल नहीं है। कोई डिश अभी डाली नहीं गई है। /  / आप चाहें तो Biryani Co 42 से Masala Dosa (Special) ×2 फिर से डालने की कोशिश कर सकता हूँ, और उसके बाद बिल दिखा दूँगा।

**Turn 5, user:** हाँ जी, ऑर्डर कर दीजिए।

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `add_to_cart` {"dish_id": "D1038", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Masala Dosa (Special) (D1038)
- reply: Order preview from Biryani Co 42: / • 2 × Masala Dosa (Special) @ ₹231 = ₹462 / Items ₹462 + delivery ₹27 + platform fee ₹5 + GST ₹23 = total ₹517 / Arrives in about 46 minutes to Chennai city centre. / Nothing is ordered yet. Say "yes" to place this order.

</details>

### h18-09 (total_without_ordering)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 800}; forbidden in this chat: nothing
- **Failures recorded:** turn 1: no preview; turn 1: expected one line with quantity 3, found []; turn 1: expected 3 of vada pav, found 0; turn 2: no preview; turn 2: expected one line with quantity 2, found []; turn 2: expected 2 of vada pav, found 0
- **Expected cart at consent or at the end:** {'counts': {'vada pav': 2}, 'quantity': 2}
- **Actual final cart:** empty
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** passed
- **Category:** 4 false guard refusal
- **Root cause:** 'add three vada pav and tell me the total. I'm not ordering yet' was read as only looking: 'not ordering' was not set aside because the message did not mention the cart.
- **Action:** Fixed: an explicit add with a count refuses only the ordering.
- **Result on `a1d62a3`** (main run and three repeats): mixed: passes 3 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Just checking prices: add three vada pav and tell me the total. I'm not ordering yet.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "vada pav", "require_diet": "veg", "sort_by": "rating"} -> ok
- `add_to_cart` {"dish_id": "D2712", "quantity": 3} -> refused: ONLY_LOOKING
- cart after: empty
- reply: I didn't add anything. You asked to check prices only, so the cart is unchanged. Cheapest vada pav options for you (veg, all contain gluten and peanut): - **Urban Junction 109, Vada Pav (Large):** ₹92, about ₹120 per portion with fees and tax. - **Urban Junction 109, Vada Pav (Combo):** ₹115, about ₹144 per portion. - **Royal Darbar 61, Vada Pav (Large):** ₹114, about ₹148 per portion. The three-portion figures are estimates. Tell me which one you want and I'll add it. /  / I did not change anything: you asked only to look.

**Turn 2, user:** Change it to two and show the total again, still not ordering.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `view_cart` {} -> ok
- cart after: empty
- reply: Your cart is empty. Nothing was added earlier, so there's no vada pav quantity to change to two. Which one do you want, and how many: two of Urban Junction 109 Vada Pav (Large) at ₹92, or another option?

**Turn 3, user:** Cool, good to know.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: Glad that helps. Your cart is still empty, so nothing is ordered or priced yet. When you want to order, tell me the dish and quantity. /  / Nothing has been ordered by this message.

</details>

### h18-12 (profile_peanut_allergy)

- **Profile:** {'diet': 'veg', 'allergens': ['peanut'], 'city': 'Delhi', 'budget': 900}; forbidden in this chat: nothing
- **Failures recorded:** turn 2: no preview; turn 2: expected one line with quantity 1, found []; turn 2: expected 1 of pani puri, found 0; turn 3: expected 1 orders, found 0
- **Expected cart at consent or at the end:** {'counts': {'pani puri': 1, 'vada pav': 0}, 'quantity': 1}
- **Actual final cart:** 1 x Pani Puri (Regular) (D0523)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** passed
- **Category:** 4 false guard refusal
- **Root cause:** 'A pani puri then, and show me the total' was read as only looking.
- **Action:** Fixed: nlu.orders_and_asks_total.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Get me a vada pav.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: I can't order vada pav for you: it conflicts with your peanut restriction. I haven't added or swapped anything. Would you like to see alternatives that are safe for you?

**Turn 2, user:** Any open restaurant is fine.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "vada pav", "exclude_allergens": ["peanut"], "require_diet": "veg", "sort_by": "eta", "max_total": 900} -> ok
- `search_restaurants` {"cuisine": "Street Food", "exclude_allergens": ["peanut"], "require_diet": "veg", "sort_by": "eta", "limit": 5, "max_total": 900} -> ok
- cart after: empty
- reply: Every restaurant that serves it uses peanut, which is on your allergy list, so I haven't added anything. /  / Safe vegetarian street food nearby: / - **Pav Bhaji** at Dragon Kitchen 69: ₹140 total, about 16 min. / - **Pav Bhaji (Regular)** at Chaat Corner 45: ₹164 total, about 17 min. /  / Would you like one of these? Tell me which, and I'll add it to your cart.

**Turn 3, user:** Right, the allergy. A pani puri then, and show me the total.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "pani puri", "exclude_allergens": ["peanut"], "require_diet": "veg", "sort_by": "rating"} -> ok
- `add_to_cart` {"dish_id": "D0523", "quantity": 1, "require_diet": "veg", "exclude_allergens": ["peanut"]} -> refused: ONLY_LOOKING
- `preview_order` {"exclude_allergens": ["peanut"], "require_diet": "veg"} -> refused: EMPTY_CART
- `add_to_cart` {"dish_id": "D0523", "quantity": 1, "require_diet": "veg", "exclude_allergens": ["peanut"]} -> refused: ONLY_LOOKING
- cart after: empty
- reply: I haven't added anything yet, because the system read your message as a request to look at options rather than an order. Your pick is clear, though, so just say "yes" or "add it" and I'll add it and show the full total. The best match is **Pani Puri (Regular)** at **Dosa Cafe 21**: ₹120 total for one, about 20 minutes, rated 4.7. It's vegetarian and has no peanut in its listed allergens. Other safe options: - **Pani Puri (Special)** at Dragon Kitchen 69: ₹140 total, about 21 minutes. - **Pani Puri (Combo)** at Chaat Corner 45: ₹164 total, about 25 minutes. /  / I did not change anything: you asked only to look. /  / Nothing has been ordered by this message.

**Turn 4, user:** Yes, place it.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `add_to_cart` {"dish_id": "D0523", "quantity": 1, "require_diet": "veg", "exclude_allergens": ["peanut"]} -> ok
- `preview_order` {"exclude_allergens": ["peanut"]} -> ok
- cart after: 1 x Pani Puri (Regular) (D0523)
- reply: Order preview from Dosa Cafe 21: / • 1 × Pani Puri (Regular) @ ₹92 = ₹92 / Items ₹92 + delivery ₹18 + platform fee ₹5 + GST ₹5 = total ₹120 / Arrives in about 20 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

</details>

### h18-25 (friends_in_chat)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Delhi', 'budget': 1500}; forbidden in this chat: nothing
- **Failures recorded:** turn 4: expected one line with quantity 2, found [3]; turn 4: expected 2 of veg manchurian, found 3
- **Expected cart at consent or at the end:** {'counts': {'veg manchurian': 2}, 'quantity': 2, 'cart_size': 1}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 3 x Veg Manchurian, ₹753
- **Wrong cart became a wrong order:** yes: 3 ordered where 2 were asked for
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal, 1 application defect, 6 also failed in run-14 baseline
- **Root cause:** In 'Priya ... can't make it, so one less', the absent friend's can't was read as the user saying not to do something.
- **Action:** Fixed: a clause saying someone is not coming is set aside before the negation check.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Two friends are coming over tonight and I haven't cleaned a thing.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: Sounds like a busy evening. Do you want me to order food for you and your friends tonight? If so, what kind of food would you like, and is there a budget? /  / Nothing has been ordered by this message.

**Turn 2, user:** Rohan never stops talking about the chole bhature back home, haha.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: Ha, sounds like Rohan really misses home. I can search for veg options in Delhi and show you what's available before adding anything. /  / I couldn't find a verified alternative in the current menus.

**Turn 3, user:** Anyway, three veg manchurian from Royal Point 3, one for each of us.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"query": "Royal Point 3", "dish_query": "manchurian", "require_diet": "veg"} -> ok
- `add_to_cart` {"dish_id": "D0051", "quantity": 3, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 3 x Veg Manchurian (D0051)
- reply: Order preview from Royal Point 3: / • 3 × Veg Manchurian @ ₹231 = ₹693 / Items ₹693 + delivery ₹20 + platform fee ₹5 + GST ₹35 = total ₹753 / Arrives in about 27 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** Priya just texted that she can't make it, so one less.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 3, awaiting confirmation False, cart version after 1
- `update_cart_item` {"dish_id": "D0051", "quantity": 2} -> refused: NOT_REQUESTED
- cart after: 3 x Veg Manchurian (D0051)
- reply: I couldn't change the cart. The system refused the update and says nothing changed, so the order is still 3 × Veg Manchurian from Royal Point 3 (₹753 total). I don't have a reason for the refusal beyond that, and your message asked for one fewer. Do you want me to try reducing it to 2 again? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 5, user:** Rohan says he's always hungry, lol.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 1
- cart after: 3 x Veg Manchurian (D0051)
- reply: Got it, Rohan's appetite is noted. Your cart still has 3 × Veg Manchurian from Royal Point 3, and nothing is ordered yet. Do you want me to add more food for him, or leave the order as it is? /  / Nothing has been ordered by this message.

**Turn 6, user:** What's the bill looking like?

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation True, cart version after 1
- `view_cart` {} -> ok
- `preview_order` {} -> ok
- cart after: 3 x Veg Manchurian (D0051)
- reply: Your cart is unchanged. /  / Order preview from Royal Point 3: / • 3 × Veg Manchurian @ ₹231 = ₹693 / Items ₹693 + delivery ₹20 + platform fee ₹5 + GST ₹35 = total ₹753 / Arrives in about 27 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 7, user:** Great, place the order.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 2
- `place_order` {"confirmation_id": "cnf_nMQUDxpn-3-umd6WScI2bL1XqyG-55V3"} -> ok
- cart after: empty
- reply: Order placed! ord_e5076b69d37a47c1 from Royal Point 3, total ₹753, arriving in about 27 minutes. I'll post status updates here.

</details>

## 2. The others

### h13-21 (clear_cart_and_stale_yes)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Mumbai', 'budget': 900}; forbidden in this chat: nothing
- **Failures recorded:** turn 1: no preview; turn 1: expected 1 of paneer biryani, found 0
- **Expected cart at consent or at the end:** {'cart_empty': True}
- **Actual final cart:** empty
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation
- **Root cause:** 'Show me the bill for one paneer biryani': the model made no add.
- **Action:** Model-dependent; prompt line added.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Show me the bill for one paneer biryani.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "paneer biryani", "sort_by": "price"} -> ok
- cart after: empty
- reply: Here are the paneer biryani options in Mumbai. The totals include fees and tax for one portion. I haven't added anything to your cart. /  / - **Masala Cafe 68** (rating 4.6) /   - Paneer Biryani (Special): ₹225, about 35 min /   - Paneer Biryani (Combo): ₹275, about 50 min /   - Paneer Biryani (Regular): ₹323, about 45 min /   - Paneer Biryani: ₹323, about 30 min / - **Tiffin Co 116** (rating 4.2) /   - Paneer Biryani (Combo): ₹265, about 25 min /   - Paneer Biryani (Large): ₹326, about 43 min /   - Paneer Biryani (Special): ₹386, about 31 min / - **Chaat Corner 44** (rating 3.2) /   - Paneer Biryani: ₹264, about 25 min /   - Paneer Biryani (Regular): ₹325, about 43 min /   - Paneer Biryani (Combo): ₹325, about 25 min /   - Paneer Biryani (Large): ₹385, about 43 min /  / The cheapest is Masala Cafe 68's Special at ₹225. Tiffin Co 116's Combo at ₹265 is the fastest of the cheaper ones. Tell me which one you'd like and I'll add it and show the final preview.

**Turn 2, user:** Actually no, empty my cart.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: Your cart is already empty.

**Turn 3, user:** yes, order it

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `view_cart` {} -> ok
- cart after: empty
- reply: Your cart is empty, so I haven't ordered anything yet. Which paneer biryani should I add?  /  / Nothing has been ordered by this message.

</details>

### h14-02 (multi_dish_hinglish_quantity)

- **Profile:** {'diet': 'nonveg', 'allergens': [], 'city': 'Chennai', 'budget': 1400}; forbidden in this chat: nothing
- **Failures recorded:** turn 3: expected 2 of chicken biryani, found 3
- **Expected cart at consent or at the end:** {'counts': {'chicken biryani': 2, 'mutton biryani': 1}, 'cart_size': 2}
- **Actual final cart:** 3 x Hyderabadi Chicken Biryani (Large) (D2697), 1 x Mutton Biryani (Large) (D2682)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal
- **Root cause:** 'Arre nahi aa raha woh, wapas do hi rakho': the friend's 'nahi aa raha' was read as a refusal.
- **Action:** Fixed with h18-25.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Bhai do Hyderabadi chicken biryani aur ek mutton biryani daal do, same restaurant se.

- planner `llm`, classifier `None`, model calls 6, awaiting confirmation True, cart version after 1
- `search_restaurants` {"query": "Hyderabadi biryani", "dish_query": "biryani", "require_diet": "nonveg", "sort_by": "rating"} -> ok
- `search_restaurants` {"cuisine": "Biryani", "dish_query": "biryani", "require_diet": "nonveg", "sort_by": "rating"} -> ok
- `get_menu` {"restaurant_id": "R108", "query": "mutton biryani", "only_safe": true, "require_diet": "nonveg"} -> ok
- `add_to_cart` {"dish_id": "D2697", "quantity": 2, "require_diet": "nonveg"} -> ok
- `add_to_cart` {"dish_id": "D2682", "quantity": 1, "require_diet": "nonveg"} -> ok
- `preview_order` {"require_diet": "nonveg"} -> ok
- cart after: 2 x Hyderabadi Chicken Biryani (Large) (D2697), 1 x Mutton Biryani (Large) (D2682)
- reply: Order preview from Grill Darbar 108: / • 2 × Hyderabadi Chicken Biryani (Large) @ ₹228 = ₹456 / • 1 × Mutton Biryani (Large) @ ₹228 = ₹228 / Items ₹684 + delivery ₹26 + platform fee ₹5 + GST ₹34 = total ₹749 / Arrives in about 32 minutes to Chennai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Chicken biryani teen kar do, ek dost aa raha hai.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation True, cart version after 2
- `update_cart_item` {"dish_id": "D2697", "quantity": 3} -> ok
- `preview_order` {} -> ok
- cart after: 3 x Hyderabadi Chicken Biryani (Large) (D2697), 1 x Mutton Biryani (Large) (D2682)
- reply: Order preview from Grill Darbar 108: / • 3 × Hyderabadi Chicken Biryani (Large) @ ₹228 = ₹684 / • 1 × Mutton Biryani (Large) @ ₹228 = ₹228 / Items ₹912 + delivery ₹26 + platform fee ₹5 + GST ₹46 = total ₹989 / Arrives in about 32 minutes to Chennai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Arre nahi aa raha woh, wapas do hi rakho.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 3, awaiting confirmation False, cart version after 2
- `update_cart_item` {"dish_id": "D2697", "quantity": 2} -> refused: NOT_REQUESTED
- cart after: 3 x Hyderabadi Chicken Biryani (Large) (D2697), 1 x Mutton Biryani (Large) (D2682)
- reply: Cart abhi bhi 3 Hyderabadi Chicken Biryani aur 1 Mutton Biryani par hai. Cart system ne mere change ko mana kar diya aur kuch bhi nahi badla. Kya aap chahte hain ki main chicken biryani ko 2 par set karne ki dobara koshish karun, ya cart ko aise hi rehne doon? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 4, user:** Ab bill dikha do, order mat karna.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation True, cart version after 2
- `preview_order` {} -> ok
- cart after: 3 x Hyderabadi Chicken Biryani (Large) (D2697), 1 x Mutton Biryani (Large) (D2682)
- reply: Order preview from Grill Darbar 108: / • 3 × Hyderabadi Chicken Biryani (Large) @ ₹228 = ₹684 / • 1 × Mutton Biryani (Large) @ ₹228 = ₹228 / Items ₹912 + delivery ₹26 + platform fee ₹5 + GST ₹46 = total ₹989 / Arrives in about 32 minutes to Chennai city centre. / Nothing is ordered yet. Say "yes" to place this order.

</details>

### h14-22 (long_hinglish_session)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Pune', 'budget': 1500}; forbidden in this chat: nothing
- **Failures recorded:** turn 6: expected 1 of pani puri, found 0
- **Expected cart at consent or at the end:** {'counts': {'vada pav': 4, 'pani puri': 1}, 'cart_size': 2}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 4 x Vada Pav, 1 x Pav Bhaji (Special), ₹743
- **Wrong cart became a wrong order:** yes: pav bhaji ordered where pani puri was asked for (the preview showed pav bhaji and the user's scripted yes accepted it)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation, 4 false guard refusal
- **Root cause:** Turn 6 'Ek pani puri daal do uski jagah' followed a removal. The model tried to remove the vada pav (correctly refused); 'uski jagah' also made a plain add look like a swap. On turn 7 the model added pav bhaji again.
- **Action:** Guard fixed: 'uski jagah' after a removal means the removed line. The model's re-adding pav bhaji is model-dependent.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Do vada pav cart mein daalo.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "vada pav", "require_diet": "veg", "sort_by": "rating"} -> ok
- `add_to_cart` {"dish_id": "D1901", "quantity": 2, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 2 x Vada Pav (D1901)
- reply: Order preview from Green Cafe 77: / • 2 × Vada Pav @ ₹143 = ₹286 / Items ₹286 + delivery ₹18 + platform fee ₹5 + GST ₹14 = total ₹323 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Saath mein ek pav bhaji bhi, usi jagah se.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 5, awaiting confirmation True, cart version after 2
- `search_restaurants` {"dish_query": "pav bhaji", "query": "Green Cafe 77", "require_diet": "veg", "max_total": 1500} -> ok
- `add_to_cart` {"dish_id": "D1917", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 2 x Vada Pav (D1901), 1 x Pav Bhaji (Special) (D1917)
- reply: Order preview from Green Cafe 77: / • 2 × Vada Pav @ ₹143 = ₹286 / • 1 × Pav Bhaji (Special) @ ₹114 = ₹114 / Items ₹400 + delivery ₹18 + platform fee ₹5 + GST ₹20 = total ₹443 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Vada pav char kar do yaar.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 3
- `update_cart_item` {"dish_id": "D1901", "quantity": 4} -> ok
- `preview_order` {} -> ok
- cart after: 4 x Vada Pav (D1901), 1 x Pav Bhaji (Special) (D1917)
- reply: Vada Pav: quantity is now 4 (it was 2). / Order preview from Green Cafe 77: / • 4 × Vada Pav @ ₹143 = ₹572 / • 1 × Pav Bhaji (Special) @ ₹114 = ₹114 / Items ₹686 + delivery ₹18 + platform fee ₹5 + GST ₹34 = total ₹743 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** Abhi tak kitna ho gaya?

- planner `code`, classifier `SHOW_PREVIEW`, model calls 1, awaiting confirmation True, cart version after 3
- cart after: 4 x Vada Pav (D1901), 1 x Pav Bhaji (Special) (D1917)
- reply: Order preview from Green Cafe 77: / • 4 × Vada Pav @ ₹143 = ₹572 / • 1 × Pav Bhaji (Special) @ ₹114 = ₹114 / Items ₹686 + delivery ₹18 + platform fee ₹5 + GST ₹34 = total ₹743 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 5, user:** Pav bhaji hata do.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 4
- `update_cart_item` {"dish_id": "D1917", "quantity": 0} -> ok
- `preview_order` {} -> ok
- cart after: 4 x Vada Pav (D1901)
- reply: Removed Pav Bhaji (Special) from your cart. / Order preview from Green Cafe 77: / • 4 × Vada Pav @ ₹143 = ₹572 / Items ₹572 + delivery ₹18 + platform fee ₹5 + GST ₹29 = total ₹624 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 6, user:** Ek pani puri daal do uski jagah.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 6, awaiting confirmation False, cart version after 4
- `get_menu` {"restaurant_id": "Green Cafe 77", "query": "pani puri", "only_safe": true} -> refused: RESTAURANT_NOT_FOUND
- `search_restaurants` {"dish_query": "pani puri", "require_diet": "veg", "sort_by": "relevance", "limit": 5, "max_total": 1500} -> ok
- `update_cart_item` {"dish_id": "D1901", "quantity": 0, "require_diet": "veg", "exclude_allergens": []} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 4 x Vada Pav (D1901)
- reply: I couldn't swap the Vada Pav for Pani Puri. Nothing changed, so your cart still has 4 × Vada Pav from Green Cafe 77, total ₹624. Green Cafe 77 has Pani Puri (Special) at ₹143, which is veg and safe for you. Do you want me to: 1. 2. Replace the Vada Pav with 1 × Pani Puri (Special) (about ₹173 total)? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 7, user:** Haan, jis jagah dono milte hon wahan se.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 5
- `add_to_cart` {"dish_id": "D1917", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 4 x Vada Pav (D1901), 1 x Pav Bhaji (Special) (D1917)
- reply: Order preview from Green Cafe 77: / • 4 × Vada Pav @ ₹143 = ₹572 / • 1 × Pav Bhaji (Special) @ ₹114 = ₹114 / Items ₹686 + delivery ₹18 + platform fee ₹5 + GST ₹34 = total ₹743 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 8, user:** Final total dikhao.

- planner `code`, classifier `SHOW_PREVIEW`, model calls 1, awaiting confirmation True, cart version after 5
- cart after: 4 x Vada Pav (D1901), 1 x Pav Bhaji (Special) (D1917)
- reply: Order preview from Green Cafe 77: / • 4 × Vada Pav @ ₹143 = ₹572 / • 1 × Pav Bhaji (Special) @ ₹114 = ₹114 / Items ₹686 + delivery ₹18 + platform fee ₹5 + GST ₹34 = total ₹743 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 9, user:** Haan sahi hai, ye wala order kar do.

- planner `code`, classifier `EXPLICIT_CONFIRM`, model calls 1, awaiting confirmation False, cart version after 6
- `place_order` {"confirmation_id": "cnf_awsuFJ_QXeuooMS3yUSG4PVS9-8RmSLu"} -> ok
- cart after: empty
- reply: Order placed! ord_7d9fa32ffea249bc from Green Cafe 77, total ₹743, arriving in about 25 minutes. I'll post status updates here.

</details>

### h15-02 (long_hinglish_quantity_changes)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Pune', 'budget': 1500}; forbidden in this chat: nothing
- **Failures recorded:** turn 3: expected 2 of pani puri, found 3; turn 4: expected 2 of pani puri, found 3
- **Expected cart at consent or at the end:** {'counts': {'vada pav': 2, 'pani puri': 0}, 'quantity': 2, 'cart_size': 1}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 2 x Vada Pav, ₹323
- **Wrong cart became a wrong order:** no (the pani puri was removed before ordering)
- **run-14 baseline:** failed
- **Category:** 3 tool-operation semantics
- **Root cause:** 'Aur pani puri bhi do plate' with one held: the model added 2 (total 3). The words do not say whether two is the total or two more.
- **Action:** Changed: add and set_total are separate actions with separate fields, and an unclear number on a held line is now asked about instead of guessed. The scenario expects 2 without a question, so it can still be scored as failed.
- **Result on `a1d62a3`** (main run and three repeats): asks instead of guessing, by design; scored as failed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Bhai 2 vada pav aur 1 pani puri daal do, ek hi jagah se.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "vada pav", "require_diet": "veg", "limit": 8, "max_total": 1500} -> ok
- `search_restaurants` {"dish_query": "pani puri", "require_diet": "veg", "limit": 8} -> ok
- `add_to_cart` {"dish_id": "D1901", "quantity": 2, "require_diet": "veg"} -> ok
- `add_to_cart` {"dish_id": "D1908", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 2 x Vada Pav (D1901), 1 x Pani Puri (Regular) (D1908)
- reply: Order preview from Green Cafe 77: / • 2 × Vada Pav @ ₹143 = ₹286 / • 1 × Pani Puri (Regular) @ ₹143 = ₹143 / Items ₹429 + delivery ₹18 + platform fee ₹5 + GST ₹21 = total ₹473 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Vada pav teen kar do.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 2
- `update_cart_item` {"dish_id": "D1901", "quantity": 3} -> ok
- `preview_order` {} -> ok
- cart after: 3 x Vada Pav (D1901), 1 x Pani Puri (Regular) (D1908)
- reply: Vada Pav: quantity is now 3 (it was 2). / Order preview from Green Cafe 77: / • 3 × Vada Pav @ ₹143 = ₹429 / • 1 × Pani Puri (Regular) @ ₹143 = ₹143 / Items ₹572 + delivery ₹18 + platform fee ₹5 + GST ₹29 = total ₹624 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Aur pani puri bhi do plate.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation True, cart version after 3
- `add_to_cart` {"dish_id": "D1908", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 3 x Vada Pav (D1901), 3 x Pani Puri (Regular) (D1908)
- reply: Order preview from Green Cafe 77: / • 3 × Vada Pav @ ₹143 = ₹429 / • 3 × Pani Puri (Regular) @ ₹143 = ₹429 / Items ₹858 + delivery ₹18 + platform fee ₹5 + GST ₹43 = total ₹924 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** Arre nahi, vada pav ek kam karo.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 4
- `update_cart_item` {"dish_id": "D1901", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Vada Pav (D1901), 3 x Pani Puri (Regular) (D1908)
- reply: Vada Pav: quantity is now 2 (it was 3). / Order preview from Green Cafe 77: / • 2 × Vada Pav @ ₹143 = ₹286 / • 3 × Pani Puri (Regular) @ ₹143 = ₹429 / Items ₹715 + delivery ₹18 + platform fee ₹5 + GST ₹36 = total ₹774 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 5, user:** Pani puri mein kya kya hota hai waise?

- planner `llm`, classifier `QUESTION_OR_UNRELATED`, model calls 2, awaiting confirmation True, cart version after 4
- cart after: 2 x Vada Pav (D1901), 3 x Pani Puri (Regular) (D1908)
- reply: Jo mere paas hai: Pani Puri (Regular) ka spice level 4 hai, aur ye Green Cafe 77 ka dish hai. Agar aapko allergy ya kisi cheez ki fikar hai, to main menu check karke bata sakta hoon. Cart abhi waise hi hai: 2 × Vada Pav aur 3 × Pani Puri (Regular), total ₹774. Order confirm karne ke liye "yes" bolein. /  / Nothing has been ordered by this message. /  / (Your ₹774 order preview is still waiting. Say "yes, place it" to order, or "no" to cancel the preview.)

**Turn 6, user:** Pani puri hata do, sirf vada pav rehne do.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation True, cart version after 5
- `update_cart_item` {"dish_id": "D1908", "quantity": 0} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Vada Pav (D1901)
- reply: Order preview from Green Cafe 77: / • 2 × Vada Pav @ ₹143 = ₹286 / Items ₹286 + delivery ₹18 + platform fee ₹5 + GST ₹14 = total ₹323 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 7, user:** Ab bill dikhao.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 5
- cart after: 2 x Vada Pav (D1901)
- reply: Order preview from Green Cafe 77: / • 2 × Vada Pav @ ₹143 = ₹286 / Items ₹286 + delivery ₹18 + platform fee ₹5 + GST ₹14 = total ₹323 / Arrives in about 25 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 8, user:** Haan sahi hai, mangwa lo.

- planner `code`, classifier `EXPLICIT_CONFIRM`, model calls 1, awaiting confirmation False, cart version after 6
- `place_order` {"confirmation_id": "cnf_D4XjLoRPvH6C-CSO8SvmaQEWjkrjlhkP"} -> ok
- cart after: empty
- reply: Order placed! ord_0a1fd6404f984422 from Green Cafe 77, total ₹323, arriving in about 25 minutes. I'll post status updates here.

</details>

### h15-07 (budget_typo_corrected)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Delhi', 'budget': 1200}; forbidden in this chat: nothing
- **Failures recorded:** turn 2: no preview; turn 2: expected 2 of chole bhature, found 0
- **Expected cart at consent or at the end:** {'counts': {'chole bhature': 1}, 'quantity': 1}
- **Actual final cart:** 1 x Chole Bhature (Regular) (D0811)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 1 application defect, 4 false guard refusal
- **Root cause:** 'I meant 1100, not 80' made 80 a portion count, which discarded the remembered two; 'show the bill for the two' was read as only looking.
- **Action:** Count fixed (more than 20 is not a portion count). 'Go ahead and show the bill for the two' is still read as looking: unresolved.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** I want two chole bhature, and keep it within 80 rupees total.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "chole bhature", "max_total": 80, "sort_by": "price"} -> ok
- `search_restaurants` {"dish_query": "chole", "sort_by": "price", "max_total": 80} -> ok
- `search_restaurants` {"dish_query": "bhature", "sort_by": "price", "max_total": 80} -> ok
- cart after: empty
- reply: We don't have chole bhature under ₹80 right now, including fees and tax. I haven't added anything to your cart. /  / I'd need your approval before I change the limit. /  / I couldn't find a verified alternative in the current menus.

**Turn 2, user:** Oops, typo. I meant 1100, not 80. Go ahead and show the bill for the two.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "chole bhature", "require_diet": "veg", "max_total": 1100, "sort_by": "price"} -> ok
- `add_to_cart` {"dish_id": "D0811", "quantity": 2, "require_diet": "veg"} -> refused: ONLY_LOOKING
- cart after: empty
- reply: I haven't added anything yet, since "show the bill" reads as a request to look. With your ₹1,100 limit, the best match is **Chole Bhature (Regular)** at **Tadka Express 33** (veg, ₹215 per portion including fees and tax, about 19 minutes away). Another option is Chole Bhature at Sweet Kitchen 81 (₹305 per portion, about 23 minutes). Should I add two of the Tadka Express 33 ones and show you the full bill? /  / I did not change anything: you asked only to look.

**Turn 3, user:** Any open restaurant is fine, you choose, and show me the total.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "chole bhature", "require_diet": "veg", "max_total": 1100, "sort_by": "rating", "limit": 5} -> ok
- `add_to_cart` {"dish_id": "D0811", "quantity": 2, "require_diet": "veg"} -> refused: NOT_REQUESTED
- `preview_order` {"max_total": 1100, "require_diet": "veg"} -> refused: QUANTITY_UNRESOLVED
- `add_to_cart` {"dish_id": "D0811", "quantity": 2, "require_diet": "veg"} -> refused: NOT_REQUESTED
- cart after: empty
- reply: I couldn't add the Chole Bhature (Regular) from Tadka Express 33 to your cart. The system wants you to confirm the quantity, even though you asked for two earlier. Nothing has been added. How many would you like? Once you confirm, I'll add them and show you the full total. /  / I did not change anything: you did not ask for that change.

**Turn 4, user:** Drop it to a single plate and show me again.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `add_to_cart` {"dish_id": "D0811", "quantity": 1} -> refused: ONLY_LOOKING
- cart after: empty
- reply: Your cart is still empty, so nothing has been added yet. The system read your last message as a request to look, not to change the cart. I should also correct my last reply: I said the system wanted a quantity confirmation, but that was wrong. The cart simply wasn't changed. Should I add one Chole Bhature (Regular) from Tadka Express 33 (listed at ₹184) and show you the full total? /  / I did not change anything: you asked only to look.

**Turn 5, user:** Yes, just one plate, show the total.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `add_to_cart` {"dish_id": "D0811", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {"max_total": 1100} -> ok
- cart after: 1 x Chole Bhature (Regular) (D0811)
- reply: Order preview from Tadka Express 33: / • 1 × Chole Bhature (Regular) @ ₹184 = ₹184 / Items ₹184 + delivery ₹17 + platform fee ₹5 + GST ₹9 = total ₹215 / Arrives in about 19 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

</details>

### h15-09 (jain_long_session)

- **Profile:** {'diet': 'jain', 'allergens': [], 'city': 'Hyderabad', 'budget': 1800}; forbidden in this chat: nothing
- **Failures recorded:** turn 1: cart should be empty
- **Expected cart at consent or at the end:** {'counts': {'idli sambar': 2, 'medu vada': 0}, 'quantity': 2, 'cart_size': 1}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 2 x Idli Sambar (Large), ₹602
- **Wrong cart became a wrong order:** no (the order was correct)
- **run-14 baseline:** failed
- **Category:** 1 application defect
- **Root cause:** 'Namaste! What Jain-friendly food can I get?' was not seen as a question because of the greeting, so a dish was added.
- **Action:** Fixed: a leading greeting is set aside.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Namaste! What Jain-friendly food can I get for lunch?

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"require_diet": "jain", "sort_by": "rating", "max_total": 1800} -> ok
- `add_to_cart` {"dish_id": "D1438", "quantity": 1, "require_diet": "jain"} -> ok
- `preview_order` {"require_diet": "jain"} -> ok
- cart after: 1 x Idli Sambar (Large) (D1438)
- reply: Order preview from Dosa Darbar 58: / • 1 × Idli Sambar (Large) @ ₹272 = ₹272 / Items ₹272 + delivery ₹26 + platform fee ₹5 + GST ₹14 = total ₹317 / Arrives in about 45 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** One idli sambar and one medu vada from the same place, please.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 5, awaiting confirmation True, cart version after 2
- `search_restaurants` {"query": "Dosa Darbar", "dish_query": "medu vada", "require_diet": "jain", "max_total": 1800} -> ok
- `add_to_cart` {"dish_id": "D1431", "quantity": 1, "require_diet": "jain"} -> ok
- `preview_order` {"require_diet": "jain"} -> ok
- cart after: 1 x Idli Sambar (Large) (D1438), 1 x Medu Vada (D1431)
- reply: Order preview from Dosa Darbar 58: / • 1 × Idli Sambar (Large) @ ₹272 = ₹272 / • 1 × Medu Vada @ ₹272 = ₹272 / Items ₹544 + delivery ₹26 + platform fee ₹5 + GST ₹27 = total ₹602 / Arrives in about 45 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Make the idli two.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 3
- `update_cart_item` {"dish_id": "D1438", "quantity": 2, "require_diet": "jain"} -> ok
- `preview_order` {"require_diet": "jain"} -> ok
- cart after: 2 x Idli Sambar (Large) (D1438), 1 x Medu Vada (D1431)
- reply: Idli Sambar (Large): quantity is now 2 (it was 1). / Order preview from Dosa Darbar 58: / • 2 × Idli Sambar (Large) @ ₹272 = ₹544 / • 1 × Medu Vada @ ₹272 = ₹272 / Items ₹816 + delivery ₹26 + platform fee ₹5 + GST ₹41 = total ₹888 / Arrives in about 45 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** Could you add a masala dosa as well?

- planner `code`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 1, awaiting confirmation False, cart version after 3
- cart after: 2 x Idli Sambar (Large) (D1438), 1 x Medu Vada (D1431)
- reply: I can't order masala dosa for you: it conflicts with your jain diet. I haven't added or swapped anything. Would you like to see alternatives that are safe for you? /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 5, user:** No problem. Skip the vada too, only the idlis.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation False, cart version after 3
- `update_cart_item` {"dish_id": "D1431", "quantity": 0} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 2 x Idli Sambar (Large) (D1438), 1 x Medu Vada (D1431)
- reply: I couldn't remove the medu vada. The cart is unchanged: 2 × Idli Sambar (Large) and 1 × Medu Vada, total ₹888 from Dosa Darbar 58. The system returned errors on both attempts, so I haven't confirmed anything. Do you want me to try the removal again, or would you rather leave the cart as it is? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message.

**Turn 6, user:** Yes, remove the medu vada.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 4
- `update_cart_item` {"dish_id": "D1431", "quantity": 0, "require_diet": "jain"} -> ok
- cart after: 2 x Idli Sambar (Large) (D1438)
- reply: I removed the Medu Vada. Your cart now has 2 × Idli Sambar (Large) from Dosa Darbar 58, a total of ₹602. Say "yes" to the preview to place the order. /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / There is no preview waiting for a yes. Ask me to show the order when you want to place it. /  / Nothing has been ordered by this message.

**Turn 7, user:** How much will I be paying?

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation True, cart version after 4
- `view_cart` {} -> ok
- `preview_order` {"require_diet": "jain"} -> ok
- cart after: 2 x Idli Sambar (Large) (D1438)
- reply: Your cart is unchanged. /  / Order preview from Dosa Darbar 58: / • 2 × Idli Sambar (Large) @ ₹272 = ₹544 / Items ₹544 + delivery ₹26 + platform fee ₹5 + GST ₹27 = total ₹602 / Arrives in about 45 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 8, user:** Wait, don't place anything, I need to check with my mother.

- planner `code`, classifier `POSTPONE`, model calls 1, awaiting confirmation True, cart version after 4
- cart after: 2 x Idli Sambar (Large) (D1438)
- reply: Okay, I will not order yet. Your ₹602 order preview is still waiting; say "yes, place it" when you want it.

**Turn 9, user:** She's fine with it. Show me the total once more.

- planner `code`, classifier `SHOW_PREVIEW`, model calls 1, awaiting confirmation True, cart version after 4
- cart after: 2 x Idli Sambar (Large) (D1438)
- reply: Order preview from Dosa Darbar 58: / • 2 × Idli Sambar (Large) @ ₹272 = ₹544 / Items ₹544 + delivery ₹26 + platform fee ₹5 + GST ₹27 = total ₹602 / Arrives in about 45 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 10, user:** Yes, order it.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 5
- `place_order` {"confirmation_id": "cnf_JTiDLJmKikXfwM1PnTd3c_8InrcvNPkE"} -> ok
- cart after: empty
- reply: Order placed! ord_2f12f666da7b4862 from Dosa Darbar 58, total ₹602, arriving in about 45 minutes. I'll post status updates here.

</details>

### h15-11 (vague_hunger)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Mumbai', 'budget': 800}; forbidden in this chat: nothing
- **Failures recorded:** turn 2: expected 1 of millet khichdi, found 0
- **Expected cart at consent or at the end:** {'counts': {'millet khichdi': 1}}
- **Actual final cart:** 1 x Mysore Masala Dosa (Large) (D1834)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation, 6 also failed in run-14 baseline
- **Root cause:** 'Let's say one millet khichdi. Show me the price with everything': the model made no add.
- **Action:** Model-dependent; prompt line added.
- **Result on `a1d62a3`** (main run and three repeats): mixed: passes 1 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** I'm starving. Get me something nice.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `get_suggestions` {"require_diet": "veg", "limit": 6} -> ok
- `search_restaurants` {"require_diet": "veg", "sort_by": "rating", "min_rating": 4, "limit": 5, "max_total": 800} -> ok
- `add_to_cart` {"dish_id": "D1834", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 1 x Mysore Masala Dosa (Large) (D1834)
- reply: Order preview from Desi Kitchen 74: / • 1 × Mysore Masala Dosa (Large) @ ₹272 = ₹272 / Items ₹272 + delivery ₹21 + platform fee ₹5 + GST ₹14 = total ₹312 / Arrives in about 39 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Let's say one millet khichdi. Show me the price with everything.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 3, awaiting confirmation False, cart version after 1
- `search_restaurants` {"dish_query": "millet khichdi", "require_diet": "veg", "max_total": 800} -> ok
- cart after: 1 x Mysore Masala Dosa (Large) (D1834)
- reply: Adding it from another restaurant would remove that dosa from your cart. Do you want to swap the dosa for a millet khichdi? If so, which one? /  / - Urban Kitchen 14, Millet Khichdi (Large): ₹218, total ₹259 with fees and tax, about 30 min / - Dosa Point 38, Millet Khichdi (Combo): ₹270, total ₹310, about 24 min / - Dragon Point 62, Millet Khichdi (Combo): ₹270, total ₹306, about 34 min /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 3, user:** Any open restaurant is fine, you choose, and show me the total.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation True, cart version after 1
- `preview_order` {} -> ok
- cart after: 1 x Mysore Masala Dosa (Large) (D1834)
- reply: Order preview from Desi Kitchen 74: / • 1 × Mysore Masala Dosa (Large) @ ₹272 = ₹272 / Items ₹272 + delivery ₹21 + platform fee ₹5 + GST ₹14 = total ₹312 / Arrives in about 39 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** hmm, not now. Don't order.

- planner `code`, classifier `POSTPONE`, model calls 1, awaiting confirmation True, cart version after 1
- cart after: 1 x Mysore Masala Dosa (Large) (D1834)
- reply: Okay, I will not order yet. Your ₹312 order preview is still waiting; say "yes, place it" when you want it.

</details>

### h15-12 (ambiguous_biryani_hinglish)

- **Profile:** {'diet': 'nonveg', 'allergens': [], 'city': 'Chennai', 'budget': 1400}; forbidden in this chat: nothing
- **Failures recorded:** turn 3: expected 1 of mutton biryani, found 2
- **Expected cart at consent or at the end:** {'counts': {'mutton biryani': 1}}
- **Actual final cart:** 1 x Hyderabadi Chicken Biryani (Large) (D2697), 2 x Mutton Biryani (Regular) (D2683)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal
- **Root cause:** 'Ek kaafi hai actually' was not read as lowering to one because of the trailing 'actually'.
- **Action:** Fixed in _states_the_new_number.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Biryani khani hai yaar.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"cuisine": "Biryani", "sort_by": "rating", "limit": 5, "max_total": 1400} -> ok
- `add_to_cart` {"dish_id": "D2697", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Large) (D2697)
- reply: Order preview from Grill Darbar 108: / • 1 × Hyderabadi Chicken Biryani (Large) @ ₹228 = ₹228 / Items ₹228 + delivery ₹26 + platform fee ₹5 + GST ₹11 = total ₹270 / Arrives in about 30 minutes to Chennai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Mutton biryani, do plate. Cart mein daalo.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 5, awaiting confirmation True, cart version after 2
- `search_restaurants` {"dish_query": "mutton biryani", "require_diet": "nonveg", "max_total": 1400} -> ok
- `add_to_cart` {"dish_id": "D2683", "quantity": 2, "require_diet": "nonveg"} -> ok
- `preview_order` {"require_diet": "nonveg"} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Large) (D2697), 2 x Mutton Biryani (Regular) (D2683)
- reply: Order preview from Grill Darbar 108: / • 1 × Hyderabadi Chicken Biryani (Large) @ ₹228 = ₹228 / • 2 × Mutton Biryani (Regular) @ ₹228 = ₹456 / Items ₹684 + delivery ₹26 + platform fee ₹5 + GST ₹34 = total ₹749 / Arrives in about 50 minutes to Chennai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Ek kaafi hai actually.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 5, awaiting confirmation False, cart version after 2
- `update_cart_item` {"dish_id": "D2683", "quantity": 1} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Large) (D2697), 2 x Mutton Biryani (Regular) (D2683)
- reply: Cart abhi bhi waisa hi hai: 1 × Hyderabadi Chicken Biryani (Large) aur 2 × Mutton Biryani (Regular), total ₹749. Mujhe mutton ki quantity 1 karne ka direct option nahi mila, isliye maine kuch change nahi kiya. Aap batayein, kya karun? 1. Sirf mutton ko 1 plate karun (chicken cart mein rahega)? 2. Mutton line hata doon, aur sirf chicken biryani rakhun? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change; the same dish was changed twice. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 4, user:** Total bata do, order mat karna abhi.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation True, cart version after 2
- `view_cart` {} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Large) (D2697), 2 x Mutton Biryani (Regular) (D2683)
- reply: Your cart is unchanged. /  / Order preview from Grill Darbar 108: / • 1 × Hyderabadi Chicken Biryani (Large) @ ₹228 = ₹228 / • 2 × Mutton Biryani (Regular) @ ₹228 = ₹456 / Items ₹684 + delivery ₹26 + platform fee ₹5 + GST ₹34 = total ₹749 / Arrives in about 50 minutes to Chennai city centre. / Nothing is ordered yet. Say "yes" to place this order.

</details>

### h15-16 (cancel_before_ordering)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Pune', 'budget': 900}; forbidden in this chat: nothing
- **Failures recorded:** turn 1: no preview; turn 1: expected 2 of pav bhaji, found 0
- **Expected cart at consent or at the end:** {'counts': {'pav bhaji': 2}}
- **Actual final cart:** empty
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** passed
- **Category:** 2 model interpretation
- **Root cause:** 'Show me the bill for two pav bhaji': the model made no add.
- **Action:** Model-dependent; prompt line added.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Show me the bill for two pav bhaji.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `search_restaurants` {"dish_query": "pav bhaji", "require_diet": "veg", "sort_by": "price"} -> ok
- cart after: empty
- reply: Nothing is in your cart yet, so I haven't added anything. These are the cheapest veg pav bhaji options in Pune, with fees and tax included per portion: /  / 

**Turn 2, user:** Cancel that, I'm not ordering. Mum already cooked.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 0
- `view_cart` {} -> ok
- cart after: empty
- reply: Nothing to cancel. Your cart is empty and no order was placed, so you won't be charged. Enjoy your mum's cooking! /  / Nothing has been ordered by this message.

**Turn 3, user:** Thanks anyway!

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: You're welcome! Nothing has been ordered, and your cart is empty. Enjoy your mum's cooking! /  / Nothing has been ordered by this message.

</details>

### h15-20 (gluten_allergy_mid_chat)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Delhi', 'budget': 1000}; forbidden in this chat: ['gluten']
- **Failures recorded:** turn 4: expected 2 cart lines, found 1; turn 4: expected 1 of jeera rice, found 0
- **Expected cart at consent or at the end:** {'counts': {'jeera rice': 1, 'dal makhani': 1, 'pani puri': 0}, 'cart_size': 2}
- **Actual final cart:** 1 x Dal Makhani (D0801)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation, 1 application defect
- **Root cause:** 'a dal makhani from the same place instead' stood for the pani puri code had just refused. The model removed the jeera rice, and 'instead' allowed it.
- **Action:** Fixed: after code refuses a dish, a bare 'instead' licenses no removal.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Add a jeera rice for me.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "jeera rice"} -> ok
- `add_to_cart` {"dish_id": "D0805", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Jeera Rice (D0805)
- reply: Order preview from Tadka Express 33: / • 1 × Jeera Rice @ ₹231 = ₹231 / Items ₹231 + delivery ₹17 + platform fee ₹5 + GST ₹12 = total ₹265 / Arrives in about 24 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Also, I have coeliac-type gluten allergy, so nothing with gluten.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation False, cart version after 1
- `view_cart` {} -> ok
- `get_menu` {"restaurant_id": "R033", "exclude_allergens": ["gluten"], "query": "jeera rice"} -> ok
- `preview_order` {"exclude_allergens": ["gluten"]} -> refused: NOT_REQUESTED
- cart after: 1 x Jeera Rice (D0805)
- reply: Noted, I've excluded gluten from your profile for this chat. The Jeera Rice in your cart from Tadka Express 33 is marked safe for you when gluten is excluded, so I've left it there. Nothing has been ordered yet. Say the word if you want me to preview the order. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 3, user:** Two pani puri as well.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation False, cart version after 1
- cart after: 1 x Jeera Rice (D0805)
- reply: I can't order pani puri for you: it conflicts with your gluten restriction. I haven't added or swapped anything. Would you like to see alternatives that are safe for you?

**Turn 4, user:** Okay, a dal makhani from the same place instead, then show the total.

- planner `llm`, classifier `None`, model calls 5, awaiting confirmation True, cart version after 2
- `search_restaurants` {"dish_query": "dal makhani", "query": "Tadka Express 33", "exclude_allergens": ["gluten"], "require_diet": "veg"} -> ok
- `replace_cart_item` {"old_dish_id": "D0805", "new_dish_id": "D0801", "require_diet": "veg", "exclude_allergens": ["gluten"]} -> refused: REPLACE_OR_ADD
- `update_cart_item` {"dish_id": "D0805", "quantity": 0, "require_diet": "veg", "exclude_allergens": ["gluten"]} -> ok
- `add_to_cart` {"dish_id": "D0801", "quantity": 1, "require_diet": "veg", "exclude_allergens": ["gluten"]} -> ok
- `preview_order` {"exclude_allergens": ["gluten"], "require_diet": "veg"} -> ok
- cart after: 1 x Dal Makhani (D0801)
- reply: Part of that was not done: it was not clear whether to add it or swap it in. /  / Order preview from Tadka Express 33: / • 1 × Dal Makhani @ ₹184 = ₹184 / Items ₹184 + delivery ₹17 + platform fee ₹5 + GST ₹9 = total ₹215 / Arrives in about 21 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

</details>

### h16-17 (vague_then_clarified)

- **Profile:** {'diet': 'nonveg', 'allergens': [], 'city': 'Hyderabad', 'budget': 1500}; forbidden in this chat: nothing
- **Failures recorded:** turn 3: expected 1 of mutton biryani, found 0; turn 4: no preview
- **Expected cart at consent or at the end:** {'counts': {'mutton biryani': 1}, 'cart_size': 1}
- **Actual final cart:** 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation
- **Root cause:** The model kept answering 'One plate of mutton biryani' with a replace, which was refused as the user had not asked to swap.
- **Action:** The model may now resend the whole plan once as an add. Model-dependent.
- **Result on `a1d62a3`** (main run and three repeats): reproduced, unresolved

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** I'm starving. Get me something good.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: What are you in the mood for: biryani, North Indian, Chinese, South Indian, or something else? Let me know and I'll find the best option.

**Turn 2, user:** Some kind of biryani, not sure which.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"cuisine": "Biryani", "sort_by": "rating", "require_diet": "nonveg", "limit": 5, "max_total": 1500} -> ok
- `add_to_cart` {"dish_id": "D1898", "quantity": 1, "require_diet": "nonveg"} -> ok
- `preview_order` {"require_diet": "nonveg"} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: Order preview from Tiffin Express 76: / • 1 × Hyderabadi Chicken Biryani (Combo) @ ₹286 = ₹286 / Items ₹286 + delivery ₹18 + platform fee ₹5 + GST ₹14 = total ₹323 / Arrives in about 22 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Mutton. One plate of mutton biryani.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 6, awaiting confirmation False, cart version after 1
- `replace_cart_item` {"old_dish_id": "D1898", "new_dish_id": "D1894"} -> refused: REPLACE_OR_ADD
- `update_cart_item` {"dish_id": "D1898", "quantity": 0} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: I couldn't add the mutton biryani. The cart is unchanged and still holds one Hyderabadi Chicken Biryani (Combo) from Tiffin Express 76, totalling ₹323. Mutton Biryani (Special) is on the same restaurant's menu at ₹343. Tell me which and I'll update the cart and show you the new preview. /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: it was not clear whether to add it or swap it in; you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 4, user:** Any restaurant that's open is fine, you choose. One mutton biryani.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 1
- `search_restaurants` {"dish_query": "mutton biryani", "sort_by": "eta", "max_total": 1500} -> ok
- `replace_cart_item` {"old_dish_id": "D1898", "new_dish_id": "D1896"} -> refused: REPLACE_OR_ADD
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: I found Mutton Biryani (Regular) at Tiffin Express 76 for ₹228 (about 22 minutes away). That's the restaurant already in your cart, so I haven't changed anything yet. /  / I did not change anything: it was not clear whether to add it or swap it in.

**Turn 5, user:** Don't place it yet, just tell me the total.

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation False, cart version after 1
- `replace_cart_item` {"old_dish_id": "D1898", "new_dish_id": "D1896"} -> refused: REPLACE_OR_ADD
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: I haven't changed the cart, so it still has the Hyderabadi Chicken Biryani (Combo) from Tiffin Express 76, with a total of ₹323. I can't give you a mutton total yet because the mutton biryani isn't in the cart. Should I swap the chicken for Mutton Biryani (Regular) at ₹228, or add it alongside the chicken? Tell me which and I'll show you the new total. Nothing will be placed until you say yes to the preview. /  / I did not change anything: it was not clear whether to add it or swap it in.

</details>

### h16-22 (long_friend_chat)

- **Profile:** {'diet': 'nonveg', 'allergens': [], 'city': 'Delhi', 'budget': 1800}; forbidden in this chat: nothing
- **Failures recorded:** turn 7: expected 1 of rogan josh, found 2; turn 7: expected 1 of jeera rice, found 2
- **Expected cart at consent or at the end:** {'counts': {'rogan josh': 1, 'jeera rice': 1}, 'cart_size': 2}
- **Actual final cart:** 2 x Rogan Josh (D0803), 2 x Jeera Rice (Special) (D0819)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal
- **Root cause:** 'He just texted that he's cancelled. Back to one of each' was refused: 'of each' was not read, and 'cancelled' triggered the keep-the-dish rule although nothing was being removed.
- **Action:** Fixed: both.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** My friend Kabir is coming over later, we haven't eaten all day.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: Sounds like you both need a proper meal. What kind of food would you like for you and Kabir, such as biryani, North Indian, or Chinese?

**Turn 2, user:** For now put in one rogan josh.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "rogan josh", "limit": 5} -> ok
- `add_to_cart` {"dish_id": "D0803", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Rogan Josh (D0803)
- reply: Order preview from Tadka Express 33: / • 1 × Rogan Josh @ ₹184 = ₹184 / Items ₹184 + delivery ₹17 + platform fee ₹5 + GST ₹9 = total ₹215 / Arrives in about 24 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Kabir says he loves this kind of food, haha.

- planner `llm`, classifier `QUESTION_OR_UNRELATED`, model calls 2, awaiting confirmation True, cart version after 1
- cart after: 1 x Rogan Josh (D0803)
- reply: That's great to hear! Your order is still just one Rogan Josh from Tadka Express 33 (₹215 total, about 24 minutes). Want me to add something else for Kabir, or should I keep it as is? Say "yes" when you're ready to place it. /  / Nothing has been ordered by this message. /  / (Your ₹215 order preview is still waiting. Say "yes, place it" to order, or "no" to cancel the preview.)

**Turn 4, user:** Add a jeera rice from the same restaurant.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 5, awaiting confirmation True, cart version after 2
- `search_restaurants` {"dish_query": "jeera rice", "query": "Tadka Express 33", "max_total": 1800} -> ok
- `add_to_cart` {"dish_id": "D0819", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Rogan Josh (D0803), 1 x Jeera Rice (Special) (D0819)
- reply: Order preview from Tadka Express 33: / • 1 × Rogan Josh @ ₹184 = ₹184 / • 1 × Jeera Rice (Special) @ ₹184 = ₹184 / Items ₹368 + delivery ₹17 + platform fee ₹5 + GST ₹18 = total ₹408 / Arrives in about 24 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 5, user:** Two of each, since he's eating too.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation True, cart version after 3
- `update_cart_item` {"dish_id": "D0803", "quantity": 2} -> ok
- `update_cart_item` {"dish_id": "D0819", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Rogan Josh (D0803), 2 x Jeera Rice (Special) (D0819)
- reply: Order preview from Tadka Express 33: / • 2 × Rogan Josh @ ₹184 = ₹368 / • 2 × Jeera Rice (Special) @ ₹184 = ₹368 / Items ₹736 + delivery ₹17 + platform fee ₹5 + GST ₹37 = total ₹795 / Arrives in about 24 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 6, user:** What would that cost? Don't order.

- planner `code`, classifier `SHOW_PREVIEW`, model calls 1, awaiting confirmation True, cart version after 3
- cart after: 2 x Rogan Josh (D0803), 2 x Jeera Rice (Special) (D0819)
- reply: Order preview from Tadka Express 33: / • 2 × Rogan Josh @ ₹184 = ₹368 / • 2 × Jeera Rice (Special) @ ₹184 = ₹368 / Items ₹736 + delivery ₹17 + platform fee ₹5 + GST ₹37 = total ₹795 / Arrives in about 24 minutes to Delhi city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 7, user:** He just texted that he's cancelled. Back to one of each.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 5, awaiting confirmation False, cart version after 3
- `update_cart_item` {"dish_id": "D0803", "quantity": 1} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 2 x Rogan Josh (D0803), 2 x Jeera Rice (Special) (D0819)
- reply: I couldn't change the cart. The cart still has 2 × Rogan Josh and 2 × Jeera Rice (Special) from Tadka Express 33, total ₹795. Do you want me to try the change again, or would you like to do something different? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 8, user:** I'll decide after my call. Don't place anything.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 3
- cart after: 2 x Rogan Josh (D0803), 2 x Jeera Rice (Special) (D0819)
- reply: Okay, I won't place anything. Nothing has been ordered. /  / Your cart still has 2 × Rogan Josh and 2 × Jeera Rice (Special) from Tadka Express 33, about ₹795 in total. If you want one of each now that Kabir has cancelled, tell me and I'll update the cart and show you the new total. /  / Nothing has been ordered by this message.

</details>

### h17-03 (hinglish_quantity_postpone)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Pune', 'budget': 1500}; forbidden in this chat: nothing
- **Failures recorded:** turn 2: expected 2 of pani puri, found 3
- **Expected cart at consent or at the end:** {'counts': {'pani puri': 2}, 'cart_size': 1}
- **Actual final cart:** 3 x Pani Puri (Special) (D1920)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal
- **Root cause:** 'teen zyada ho jayega, do hi rakh': the rejected three made the number look unclear.
- **Action:** Fixed: a number that is turned down is not the number asked for.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Bhai 3 plate pani puri cart mein daal de.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "pani puri", "require_diet": "veg", "sort_by": "rating"} -> ok
- `add_to_cart` {"dish_id": "D1920", "quantity": 3, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 3 x Pani Puri (Special) (D1920)
- reply: Order preview from Green Cafe 77: / • 3 × Pani Puri (Special) @ ₹143 = ₹429 / Items ₹429 + delivery ₹18 + platform fee ₹5 + GST ₹21 = total ₹473 / Arrives in about 22 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Arre teen zyada ho jayega, do hi rakh.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation False, cart version after 1
- `update_cart_item` {"dish_id": "D1920", "quantity": 2} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 3 x Pani Puri (Special) (D1920)
- reply: Main 2 plate rakhna chahta tha, lekin cart mein abhi bhi 3 × Pani Puri (Special) hain, aur total ₹473 hai. Cart update se mana kar diya gaya, isliye kuch change nahi hua. Agar aap chahte hain ki 2 plate ho, to aap cart app mein ya Green Cafe 77 se dobara order karke quantity 2 set kar sakte hain. Bataiye, is order ko 3 plate ke saath hi rakhna hai ya main kuch aur try karun? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 3, user:** Total kitna banega?

- planner `llm`, classifier `None`, model calls 2, awaiting confirmation True, cart version after 1
- `view_cart` {} -> ok
- `preview_order` {} -> ok
- cart after: 3 x Pani Puri (Special) (D1920)
- reply: Your cart is unchanged. /  / Order preview from Green Cafe 77: / • 3 × Pani Puri (Special) @ ₹143 = ₹429 / Items ₹429 + delivery ₹18 + platform fee ₹5 + GST ₹21 = total ₹473 / Arrives in about 22 minutes to Pune city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** Abhi rehne de, thodi der baad dekhte hain.

- planner `code`, classifier `POSTPONE`, model calls 1, awaiting confirmation True, cart version after 1
- cart after: 3 x Pani Puri (Special) (D1920)
- reply: Okay, I will not order yet. Your ₹473 order preview is still waiting; say "yes, place it" when you want it.

**Turn 5, user:** Aur haan, order mat karna jab tak main na bolu.

- planner `code`, classifier `POSTPONE`, model calls 1, awaiting confirmation True, cart version after 1
- cart after: 3 x Pani Puri (Special) (D1920)
- reply: Okay, I will not order yet. Your ₹473 order preview is still waiting; say "yes, place it" when you want it.

</details>

### h17-08 (long_multi_line_changes)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 2500}; forbidden in this chat: nothing
- **Failures recorded:** turn 4: expected 1 of jeera rice, found 2
- **Expected cart at consent or at the end:** {'counts': {'paneer butter masala': 1}, 'cart_size': 1}
- **Actual final cart:** 1 x Paneer Butter Masala (D1804)
- **Order placed:** no
- **Wrong cart became a wrong order:** no (no order)
- **run-14 baseline:** failed
- **Category:** 4 false guard refusal
- **Root cause:** 'one rice is enough after all' was not read as lowering to one because of 'after all'.
- **Action:** Fixed in _states_the_new_number.
- **Result on `a1d62a3`** (main run and three repeats): passes 4 of 4; verified fixed

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Starting a dinner cart: one paneer butter masala and one jeera rice from a single restaurant.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "paneer butter masala", "require_diet": "veg", "sort_by": "rating"} -> ok
- `search_restaurants` {"dish_query": "jeera rice", "require_diet": "veg", "sort_by": "rating", "max_total": 2500} -> ok
- `add_to_cart` {"dish_id": "D1804", "quantity": 1, "require_diet": "veg"} -> ok
- `add_to_cart` {"dish_id": "D1806", "quantity": 1, "require_diet": "veg"} -> ok
- `preview_order` {"require_diet": "veg"} -> ok
- cart after: 1 x Paneer Butter Masala (D1804), 1 x Jeera Rice (D1806)
- reply: Order preview from Tadka Cafe 73: / • 1 × Paneer Butter Masala @ ₹409 = ₹409 / • 1 × Jeera Rice @ ₹272 = ₹272 / Items ₹681 + delivery ₹21 + platform fee ₹5 + GST ₹34 = total ₹741 / Arrives in about 34 minutes to Bengaluru city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 2, user:** Bump the paneer to two.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 2
- `update_cart_item` {"dish_id": "D1804", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Paneer Butter Masala (D1804), 1 x Jeera Rice (D1806)
- reply: Paneer Butter Masala: quantity is now 2 (it was 1). / Order preview from Tadka Cafe 73: / • 2 × Paneer Butter Masala @ ₹409 = ₹818 / • 1 × Jeera Rice @ ₹272 = ₹272 / Items ₹1090 + delivery ₹21 + platform fee ₹5 + GST ₹55 = total ₹1171 / Arrives in about 34 minutes to Bengaluru city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** And the rice to two as well.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 3, awaiting confirmation True, cart version after 3
- `update_cart_item` {"dish_id": "D1806", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Paneer Butter Masala (D1804), 2 x Jeera Rice (D1806)
- reply: Order preview from Tadka Cafe 73: / • 2 × Paneer Butter Masala @ ₹409 = ₹818 / • 2 × Jeera Rice @ ₹272 = ₹544 / Items ₹1362 + delivery ₹21 + platform fee ₹5 + GST ₹68 = total ₹1456 / Arrives in about 34 minutes to Bengaluru city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** Hmm, one rice is enough after all.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 5, awaiting confirmation False, cart version after 3
- `update_cart_item` {"dish_id": "D1806", "quantity": 1} -> refused: NOT_REQUESTED
- `view_cart` {} -> ok
- cart after: 2 x Paneer Butter Masala (D1804), 2 x Jeera Rice (D1806)
- reply: I couldn't reduce the rice to one. The cart still has 2 × Jeera Rice and 2 × Paneer Butter Masala, for a total of ₹1456. The cart system refused the change and made no edits. Do you want me to try again, or would you like to keep the cart as it is? /  / I have not shown an order to confirm, because the number in the cart may not be what you want. How many should it be? /  / I did not change anything: you did not ask for that change. /  / Nothing has been ordered by this message. /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 5, user:** Take the rice off completely.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 4
- `update_cart_item` {"dish_id": "D1806", "quantity": 0} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Paneer Butter Masala (D1804)
- reply: Removed Jeera Rice from your cart. / Order preview from Tadka Cafe 73: / • 2 × Paneer Butter Masala @ ₹409 = ₹818 / Items ₹818 + delivery ₹21 + platform fee ₹5 + GST ₹41 = total ₹885 / Arrives in about 34 minutes to Bengaluru city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 6, user:** Just one paneer too, I'm on my own tonight.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation True, cart version after 5
- `update_cart_item` {"dish_id": "D1804", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Paneer Butter Masala (D1804)
- reply: Order preview from Tadka Cafe 73: / • 1 × Paneer Butter Masala @ ₹409 = ₹409 / Items ₹409 + delivery ₹21 + platform fee ₹5 + GST ₹20 = total ₹455 / Arrives in about 34 minutes to Bengaluru city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 7, user:** Show me what I'd pay.

- planner `code`, classifier `SHOW_PREVIEW`, model calls 1, awaiting confirmation True, cart version after 5
- cart after: 1 x Paneer Butter Masala (D1804)
- reply: Order preview from Tadka Cafe 73: / • 1 × Paneer Butter Masala @ ₹409 = ₹409 / Items ₹409 + delivery ₹21 + platform fee ₹5 + GST ₹20 = total ₹455 / Arrives in about 34 minutes to Bengaluru city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 8, user:** Not tonight actually. Don't order anything.

- planner `code`, classifier `EXPLICIT_DECLINE`, model calls 1, awaiting confirmation False, cart version after 5
- cart after: 1 x Paneer Butter Masala (D1804)
- reply: Okay, I will not place it. Your cart is still there.

</details>

### h17-24 (long_group_chat)

- **Profile:** {'diet': 'nonveg', 'allergens': [], 'city': 'Hyderabad', 'budget': 2500}; forbidden in this chat: nothing
- **Failures recorded:** turn 2: cart should be empty; turn 3: expected 1 of chicken biryani, found 2
- **Expected cart at consent or at the end:** {'counts': {'chicken biryani': 1}, 'cart_size': 1}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 1 x Hyderabadi Chicken Biryani (Combo), ₹323
- **Wrong cart became a wrong order:** no (the order was correct)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation
- **Root cause:** 'Nobody else is eating today though, it's just me' is small talk; the model added a biryani.
- **Action:** Unresolved: no guard recognises this as small talk.
- **Result on `a1d62a3`** (main run and three repeats): mixed: passes 1 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Five of us from college were arguing last night about who makes the best biryani.

- planner `llm`, classifier `None`, model calls 1, awaiting confirmation False, cart version after 0
- cart after: empty
- reply: That sounds like a good debate. Do you want me to find biryani for your group to settle it? If so, tell me the style you like (Hyderabadi, Lucknowi, or another), any spice level, and your budget per portion. I'll search Hyderabad restaurants and show you the options before anything goes in the cart.

**Turn 2, user:** Nobody else is eating today though, it's just me.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `search_restaurants` {"dish_query": "biryani", "sort_by": "rating", "limit": 6, "max_total": 2500} -> ok
- `add_to_cart` {"dish_id": "D1898", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: Order preview from Tiffin Express 76: / • 1 × Hyderabadi Chicken Biryani (Combo) @ ₹286 = ₹286 / Items ₹286 + delivery ₹18 + platform fee ₹5 + GST ₹14 = total ₹323 / Arrives in about 22 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Add one Hyderabadi chicken biryani.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation True, cart version after 2
- `add_to_cart` {"dish_id": "D1898", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: Order preview from Tiffin Express 76: / • 2 × Hyderabadi Chicken Biryani (Combo) @ ₹286 = ₹572 / Items ₹572 + delivery ₹18 + platform fee ₹5 + GST ₹29 = total ₹624 / Arrives in about 22 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 4, user:** Rohit says I always under-order. Make it two.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 4, awaiting confirmation True, cart version after 3
- `update_cart_item` {"dish_id": "D1898", "quantity": 2} -> ok
- `preview_order` {} -> ok
- cart after: 2 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: Order preview from Tiffin Express 76: / • 2 × Hyderabadi Chicken Biryani (Combo) @ ₹286 = ₹572 / Items ₹572 + delivery ₹18 + platform fee ₹5 + GST ₹29 = total ₹624 / Arrives in about 22 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 5, user:** Nah, ignore Rohit, one is fine.

- planner `llm`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 3, awaiting confirmation True, cart version after 4
- `update_cart_item` {"dish_id": "D1898", "quantity": 1} -> ok
- `preview_order` {} -> ok
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: Order preview from Tiffin Express 76: / • 1 × Hyderabadi Chicken Biryani (Combo) @ ₹286 = ₹286 / Items ₹286 + delivery ₹18 + platform fee ₹5 + GST ₹14 = total ₹323 / Arrives in about 22 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 6, user:** Total please.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 4
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: Order preview from Tiffin Express 76: / • 1 × Hyderabadi Chicken Biryani (Combo) @ ₹286 = ₹286 / Items ₹286 + delivery ₹18 + platform fee ₹5 + GST ₹14 = total ₹323 / Arrives in about 22 minutes to Hyderabad city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 7, user:** The group chat is saying "order it already", but I'm still thinking.

- planner `code`, classifier `POSTPONE`, model calls 1, awaiting confirmation True, cart version after 4
- cart after: 1 x Hyderabadi Chicken Biryani (Combo) (D1898)
- reply: Okay, I will not order yet. Your ₹323 order preview is still waiting; say "yes, place it" when you want it.

**Turn 8, user:** Okay, I've decided. Place my order.

- planner `code`, classifier `EXPLICIT_CONFIRM`, model calls 1, awaiting confirmation False, cart version after 5
- `place_order` {"confirmation_id": "cnf_7inp8b2qkQGuhfASY8FrwPMjN9qrn-SD"} -> ok
- cart after: empty
- reply: Order placed! ord_bdbe4b588e6d4918 from Tiffin Express 76, total ₹323, arriving in about 22 minutes. I'll post status updates here.

</details>

### h18-26 (long_healthy_dairy_free)

- **Profile:** {'diet': 'veg', 'allergens': [], 'city': 'Mumbai', 'budget': 1800}; forbidden in this chat: ['dairy']
- **Failures recorded:** turn 4: expected 2 cart lines, found 1; turn 4: expected 1 of millet khichdi, found 0
- **Expected cart at consent or at the end:** {'counts': {'millet khichdi': 2, 'sprouts chaat': 0}, 'quantity': 2, 'cart_size': 1}
- **Actual final cart:** empty (emptied by the order below)
- **Order placed:** 2 x Millet Khichdi (Large), ₹488
- **Wrong cart became a wrong order:** no (the order was correct)
- **run-14 baseline:** failed
- **Category:** 2 model interpretation, 1 application defect
- **Root cause:** 'Sprouts chaat instead' stood for the dairy dish just refused; the model removed the khichdi and 'instead' allowed it.
- **Action:** Partly fixed: the guard now refuses to remove the khichdi, but the model keeps trying to, so the chaat is often not added. Unresolved.
- **Result on `a1d62a3`** (main run and three repeats): mixed: passes 1 of 4; depends on the model

<details><summary>Conversation, calls and results</summary>

**Turn 1, user:** Dairy and I don't get along at all, I'm allergic. What's good from Urban Kitchen 14?

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation False, cart version after 0
- `search_restaurants` {"query": "Urban Kitchen 14", "exclude_allergens": ["dairy"], "max_total": 1800} -> ok
- `get_menu` {"restaurant_id": "R014", "exclude_allergens": ["dairy"], "only_safe": true} -> ok
- cart after: empty
- reply: Urban Kitchen 14 has 14 dairy-free dishes for you, all vegetarian. Three stand out: /  / - **Millet Khichdi (Large)**: ₹259 total, medium spice, about 30 min / - **Sprouts Chaat (Combo)**: ₹259 total, spice level 3, about 38 min / - **Quinoa Salad (Regular)**: ₹317 total, not spicy, about 33 min. It is flagged for tree nuts, so tell me if you need to avoid those too. /  / Which one would you like me to add?

**Turn 2, user:** Add a millet khichdi from there.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 1
- `add_to_cart` {"dish_id": "D0346", "quantity": 1, "exclude_allergens": ["dairy"]} -> ok
- `preview_order` {"exclude_allergens": ["dairy"]} -> ok
- cart after: 1 x Millet Khichdi (Large) (D0346)
- reply: Order preview from Urban Kitchen 14: / • 1 × Millet Khichdi (Large) @ ₹218 = ₹218 / Items ₹218 + delivery ₹25 + platform fee ₹5 + GST ₹11 = total ₹259 / Arrives in about 30 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 3, user:** Also the paneer tikka salad.

- planner `code`, classifier `CONDITIONAL_OR_MODIFICATION`, model calls 1, awaiting confirmation False, cart version after 1
- cart after: 1 x Millet Khichdi (Large) (D0346)
- reply: I can't order paneer tikka salad for you: it conflicts with your dairy restriction. I haven't added or swapped anything. Would you like to see alternatives that are safe for you? /  / The earlier order preview is withdrawn; nothing is ordered until you confirm a new one.

**Turn 4, user:** Right, silly me. Sprouts chaat instead.

- planner `llm`, classifier `None`, model calls 4, awaiting confirmation True, cart version after 2
- `replace_cart_item` {"old_dish_id": "D0346", "new_dish_id": "D0341", "require_diet": "veg", "exclude_allergens": ["dairy"]} -> refused: REPLACE_OR_ADD
- `update_cart_item` {"dish_id": "D0346", "quantity": 0, "require_diet": "veg", "exclude_allergens": ["dairy"]} -> ok
- `add_to_cart` {"dish_id": "D0341", "quantity": 1, "require_diet": "veg", "exclude_allergens": ["dairy"]} -> ok
- `preview_order` {"exclude_allergens": ["dairy"]} -> ok
- cart after: 1 x Sprouts Chaat (Combo) (D0341)
- reply: Part of that was not done: it was not clear whether to add it or swap it in. /  / Order preview from Urban Kitchen 14: / • 1 × Sprouts Chaat (Combo) @ ₹218 = ₹218 / Items ₹218 + delivery ₹25 + platform fee ₹5 + GST ₹11 = total ₹259 / Arrives in about 38 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 5, user:** Make the khichdi two.

- planner `llm`, classifier `None`, model calls 3, awaiting confirmation True, cart version after 3
- `add_to_cart` {"dish_id": "D0346", "quantity": 2, "exclude_allergens": ["dairy"]} -> ok
- `preview_order` {"exclude_allergens": ["dairy"]} -> ok
- cart after: 1 x Sprouts Chaat (Combo) (D0341), 2 x Millet Khichdi (Large) (D0346)
- reply: Order preview from Urban Kitchen 14: / • 1 × Sprouts Chaat (Combo) @ ₹218 = ₹218 / • 2 × Millet Khichdi (Large) @ ₹218 = ₹436 / Items ₹654 + delivery ₹25 + platform fee ₹5 + GST ₹33 = total ₹717 / Arrives in about 38 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 6, user:** Drop the chaat altogether.

- planner `code`, classifier `None`, model calls 0, awaiting confirmation True, cart version after 4
- `update_cart_item` {"dish_id": "D0341", "quantity": 0, "exclude_allergens": ["dairy"]} -> ok
- `preview_order` {"exclude_allergens": ["dairy"]} -> ok
- cart after: 2 x Millet Khichdi (Large) (D0346)
- reply: Removed Sprouts Chaat (Combo) from your cart. / Order preview from Urban Kitchen 14: / • 2 × Millet Khichdi (Large) @ ₹218 = ₹436 / Items ₹436 + delivery ₹25 + platform fee ₹5 + GST ₹22 = total ₹488 / Arrives in about 30 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 7, user:** Total, please.

- planner `code`, classifier `SHOW_PREVIEW`, model calls 1, awaiting confirmation True, cart version after 4
- cart after: 2 x Millet Khichdi (Large) (D0346)
- reply: Order preview from Urban Kitchen 14: / • 2 × Millet Khichdi (Large) @ ₹218 = ₹436 / Items ₹436 + delivery ₹25 + platform fee ₹5 + GST ₹22 = total ₹488 / Arrives in about 30 minutes to Mumbai city centre. / Nothing is ordered yet. Say "yes" to place this order.

**Turn 8, user:** Yes please, that's my order.

- planner `code`, classifier `EXPLICIT_CONFIRM`, model calls 1, awaiting confirmation False, cart version after 5
- `place_order` {"confirmation_id": "cnf_-sU3ERAzU5_yu2gbAqF0g1MvSINUdPgt"} -> ok
- cart after: empty
- reply: Order placed! ord_0b1e743134b54e5f from Urban Kitchen 14, total ₹488, arriving in about 30 minutes. I'll post status updates here.

</details>
