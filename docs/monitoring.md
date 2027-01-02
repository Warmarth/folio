# Watching over Folio: a plan

**Nothing here is built yet.** This is for the owner of Folio to read and choose from. It answers three
questions: how much data goes out, is there a sudden spike, and is someone attacking?

Limits and prices below were looked up on 1 January 2027. Check them again before you rely on them.

## Why data going out matters

Each free plan has a monthly limit. When one runs out, that part of Folio stops or costs money.

| Service | What it does for Folio | Free data out each month | What happens after that |
| --- | --- | --- | --- |
| Render | The API | 5 GB for the whole workspace, shared with Booker | Extra is billed, or your services stop until next month |
| Neon | The database | 5 GB for the project | The database stops until next month |
| Vercel | The website | 100 GB | The site can be paused |
| Cloudflare R2 | Course videos | No limit | Nothing: data out is free |

Render and Neon are the small ones, so they are the ones to watch.

## What you can already see today, for free

| Where | What it shows | What is missing |
| --- | --- | --- |
| Render, Folio's backend, **Metrics** | Data out, processor and memory | Details of each request need the Pro plan |
| Render, **Logs** | What Folio printed, for 7 days | No totals and no warnings |
| Neon, **Monitoring** | Database use | Only the last day |
| Vercel, **Firewall** | Blocked traffic. Attack Mode makes every visitor prove they are human | Only the website, not the API |

This needs no building. Looking once a week is a good start.

## What Folio could show in the admin area

A new **Monitoring** page with:

- **Data out:** today and this month, and how much of Render's 5 GB that is.
- **Requests:** how many each hour, as a chart, so a spike stands out.
- **Heaviest pages:** which parts of Folio send the most data.
- **Problems:** errors and slow answers.
- **Signs of an attack:** many wrong passwords, many new accounts at once, one address asking far too often.
- **Costly things:** AI reviews and SQL runs, which use up Groq and the server.

And one **email** when something is wrong: for example, five times more traffic than usual, or 70% of the
month's data used. At most one email an hour, so that an attack does not fill your inbox.

## How to do it without slowing Folio down

The slow way is to write every request to the database. It makes each page wait, fills the database, and
during an attack the monitoring itself would bring Folio down.

The better way is to **count, not record**:

1. Folio keeps running totals in memory: requests, data out, errors. Adding to a total takes almost no time.
2. Every 15 minutes, and only if somebody used Folio, it saves one small row for the hour.
3. The admin page reads those few rows, not thousands of requests.

Why every 15 minutes: Neon goes to sleep after 5 quiet minutes, which saves its free hours. Saving more often
would keep it awake.

What you give up: if Render restarts, up to 15 minutes of counts are lost. That is fine for spotting trends.

Before this goes live, the speed should be measured with and without it. If people could notice the difference,
it should not be merged.

## What must never be saved

- Passwords, sign-in tokens, secret keys or what people type.
- Full internet addresses for longer than needed. Keep them only for blocking, and for 7 days at most.

Addresses can count as personal data, so Folio's privacy notice should say that they are used for safety.

## The choices

| Choice | Effort | Cost | Good for |
| --- | --- | --- | --- |
| **A.** Use the dashboards you already have | None | Free | Starting today |
| **B.** The Monitoring page and warning emails above | A few files in Folio | Free | Knowing early, in one place |
| **C.** An outside service such as Sentry | Small | Free up to a limit | Details of each error |
| **D.** Send Render's logs to a log service | Small | Depends on the service | Looking back further than 7 days |

**Advice:** do A now and build B next. Add C only when errors become hard to understand. D can wait.

## What monitoring cannot do

It tells you about an attack. It does not stop one. These do:

- Limits on wrong passwords and on submissions. This matters more than the page, so it comes first.
- Vercel's Attack Mode for the website.
- Render's own protection against floods of traffic.

If an attack happens: turn on Attack Mode in Vercel, look at the heaviest pages, suspend the account if there is
one behind it, and change any key that may have leaked.

## The order to build it in

1. Limits on wrong passwords, sign-ups and submissions.
2. The counters, saved once per hour.
3. The Monitoring page.
4. The warning email.
5. Measure the speed, then decide whether to merge.

## Where the limits come from

- [Render: outbound bandwidth](https://render.com/docs/outbound-bandwidth) and [plans](https://render.com/pricing)
- [Neon: free plan limits](https://neon.com/faqs/free-plan-limits-and-quotas)
- [Vercel: pricing](https://vercel.com/pricing) and [Attack Mode](https://vercel.com/docs/vercel-firewall/attack-mode)
