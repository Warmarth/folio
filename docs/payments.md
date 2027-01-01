# How payments work in Folio

This guide is for the owner of Folio. You don't need to read any code to follow it.

## The short version

- Learners pay on **Paystack's** page, never on Folio's. Folio never sees a card number.
- There are two things to pay for: the **playgrounds** (30 days at a time) and **mentors' courses** (once).
- Folio keeps a share of each course sale. Paystack sends the rest to the mentor's bank.
- Nothing is charged, and nothing is locked, until you connect Paystack and set a price.

## Who pays whom

**The playgrounds.** You set the price. All of it is yours, minus Paystack's fee.

**A course.** The mentor sets the price. Folio's share starts at 10%. For a course of ₦10,000:

| | Amount |
| --- | --- |
| The learner pays | ₦10,000 |
| The mentor gets | ₦9,000 |
| Folio's share | ₦1,000 |

Paystack's own fee comes out of Folio's ₦1,000, so the mentor always gets the full ₦9,000. Look up the
current fee on Paystack's pricing page before you choose your share. With a small share and a cheap
course, the fee can be more than you earn.

## What happens when someone pays

1. The learner presses **Pay with Paystack** or **Buy this course**.
2. Folio writes down a payment that is **not paid yet**, and sends the learner to Paystack.
3. The learner pays there by card, transfer, or another way that Paystack offers.
4. Paystack sends the learner back to Folio.
5. Folio asks Paystack: "Did this payment arrive, and is it the right amount?"
6. Only if Paystack says yes does Folio open the playgrounds or the course.

If the learner closes the page too early, Paystack also tells Folio by itself. That message is called a
**webhook**. Folio still asks Paystack before it believes it, so a fake message does nothing.

If a learner paid, sees nothing, and presses Pay again, Folio first checks their last try from the past
day. If that one was paid, they are not sent to pay again.

## The playground subscription

- One payment gives 30 days. Paying early adds 30 days to what is left.
- It **does not renew by itself**. Nobody is charged without pressing the button.
- Mentors never pay, and exercises stay free for everyone.
- When you set a price, learners who have not paid are locked out **at once**. Tell them before you do it.
- To make the playgrounds free again, empty the price and save.

## Mentors and their courses

1. The mentor opens **Courses** and adds a bank account. Folio shows the name on the account so that they
   can check it.
2. They make a course, upload videos and press **Publish**.
3. When someone buys it, Paystack splits the money and pays the mentor's share into that account.

Once a course has been sold, the mentor can hide it but not delete it. People who bought it keep it.

## Setting it up

Do these in order. Never put a secret key in a chat, an email or GitHub.

1. **Paystack account.** Sign up at paystack.com.
2. **Test key.** Copy the *test* secret key. It starts with `sk_test_`.
3. **Render.** Open Folio's backend, then Environment. Add `PAYSTACK_SECRET_KEY` with that key and save.
4. **Webhook.** In Paystack's settings, set the webhook address to
   `https://folio-g8ju.onrender.com/api/billing/webhook`.
5. **Videos.** Follow steps 3 and 4 under "Setting it up" in the [README](../README.md#paid-content).
6. **Price.** Sign in at `/admin`, open **Payments**, set your prices and save.
7. **Try it.** Buy the playgrounds and a course as a learner, with one of Paystack's test cards. Check that
   both open, and that both show on your Payments page.
8. **Go live.** When Paystack has approved your business, set the live webhook address and put the *live*
   key (`sk_live_`) in Render in place of the test one. Mentors must then save their bank account again.

While the test key is in use, your Payments page says so. Test payments are not real money, but they do
unlock things, so go live before you invite real learners to pay.

## Your Payments page

It shows how many people subscribe now, what came in over the last 30 days, and the latest 20 payments.
The amounts are **before** Paystack's fee. For what really reaches your bank, look in Paystack.

## Problems you may meet

| What you hear | What to do |
| --- | --- |
| "I paid, but it is still locked" | Find the payment in Paystack. If it succeeded, ask them to press Pay once more: Folio finds the payment, up to a day later, without charging again. If it was longer ago, don't let them pay again. Ask a developer to check it. |
| "Money left my account, but it failed" | Look in Paystack. If the payment failed there, it is between Paystack and their bank. |
| "I want a refund" | Make it in Paystack. Folio does not take their access away by itself. |
| "This course cannot be bought right now" | The Paystack key is missing in Render, or the mentor has no bank account saved. |
| "My share didn't arrive" | Look at the payment and the payout in Paystack. Check the mentor's bank account there. |
| A mentor breaks the rules | Suspend them under People. Their courses leave the shop; people who bought them keep them. |

## What it does not do

- It does not renew subscriptions, send receipts (Paystack emails those) or work out tax.
- It does not remove access after a refund.
- The web playground's lock only hides the page, because that playground runs in the learner's own browser.
- Someone who can watch a video can still record their screen.

Selling to the public can bring tax and consumer rules with it. Ask an accountant before you go live.
