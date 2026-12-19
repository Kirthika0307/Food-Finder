# Zomato Milestone — Project Context

This document captures the full problem and program context for the **Zomato Milestone** workspace. It is the Markdown companion to [`problemStatement.txt`](./problemStatement.txt).

| Field | Value |
| --- | --- |
| **Source** | `docs/problemStatement.txt` |
| **Last updated** | 2025-12-17 |
| **Repository state** | Documentation-only (`docs/`); no application code yet |

> **Note:** `problemStatement.txt` is currently empty (0 bytes). When you paste the official brief or your milestone-specific notes into that file, keep this document in sync—or treat the raw file as canonical and mirror its contents in the sections below.

---

## Mission

**Increase the number of customer text reviews for Zomato’s Food Delivery vertical.**

You are operating as a product team inside Zomato’s **Ratings & Reviews** problem space. Later milestones build on this north-star: validate the problem, choose a segment, design and scope a solution, and ship a PRD-style deliverable.

---

## Market and product context

### Food delivery in India

- The online food delivery market in India was projected at roughly **US$43.78bn revenue in 2024**, with strong continued growth through the decade (industry estimates via Statista and similar sources cited in the case materials).
- **Zomato** and **Swiggy** dominate the market; Zomato publishes operational and strategic context in its annual reports (e.g. FY’24).

### Why reviews matter for Zomato

Reviews and ratings are core KPIs for customer satisfaction and trust on the platform. They influence:

| Stakeholder | Impact |
| --- | --- |
| **Customers** | Informed choices, fewer bad experiences, discovery of new restaurants |
| **Restaurants** | Actionable feedback on food quality, packaging, delivery, and service |
| **Zomato** | Engagement, SEO/discovery, ranking quality, transparency, and order volume |

Outcome mapping in the case study ties growth in **text reviews** to:

- Number of people who review (reviewer base)
- Number of orders
- Average number of orders per review (efficiency of the review funnel)

### How reviews work on Zomato (baseline constraints)

From the Milestone 1 product walkthrough:

- Ratings and reviews are collected in the **post-delivery** stage.
- Users can add a **detailed text review** against an order.
- Historically, **order-level reviews are not always surfaced on the restaurant page** the same way aggregate restaurant ratings are—creating a gap between user effort and visible impact (a common motivation theme in later milestones).

---

## Problem definition (program template)

Use this structure across milestones. Replace placeholders with your research, segment, and metrics.

### What is the problem?

Zomato users **do not write enough text reviews** after food delivery orders. Contributing factors commonly validated in cohort research include:

- Forgetting to review after the meal
- Review flow feels **time-consuming, boring, or high effort**
- **No incentive** or recognition for writing reviews
- Hard to find the review entry point
- Belief that **reviews do not matter** or are not seen by others
- Privacy or hesitation after negative experiences
- **Repetitive orders** from the same restaurants (less novelty → less impulse to review)

### Who faces the problem?

| Actor | Need |
| --- | --- |
| **End customers** | Trustworthy, recent, qualitative signals before ordering |
| **Restaurant partners** | Reliable UGC to improve operations and visibility |
| **Zomato** | Dense, high-quality review corpus for ranking, trust, and growth |

Typical **focus segments** chosen in the program (you refine via Milestone 2):

- Frequent orderers (e.g. **~5–8+ orders/month**)
- Tier 1 / Tier 2 urban professionals
- Zomato **Gold** vs non-Gold behavior differences
- Readers of reviews who rarely **write** reviews (“non-reviewers”)

### What business value unlocks if we solve it?

Illustrative value drivers cited across case submissions and industry research:

- Higher conversion and order volume when social proof is strong (benchmarks such as ~**18% sales uplift** are sometimes cited from CX/review literature—validate for your PRD)
- Large share of users **read** reviews before ordering; far fewer **write** them—creating a supply/demand gap
- Better restaurant quality on the platform → retention, fewer bad deliveries, stronger brand trust
- More indexed UGC → discovery and SEO benefits

### How do target users benefit?

- Faster, more confident decisions (dish/restaurant choice)
- Richer qualitative detail beyond star ratings alone
- Clearer sense that feedback **reaches** restaurants and other diners (when the product closes the loop)

### Why now?

- Food delivery **convenience** is largely solved; competition shifts toward **profitability, trust, and differentiation**
- Low review density weakens ranking quality and exploration for new restaurants
- Peers and adjacent apps invest in **simpler review UX, AI-assisted drafting, gamification, and incentives**

---

## Evidence and validation (starter patterns)

Replace with your surveys, interviews, and analytics.

| Signal | Example pattern from cohort work |
| --- | --- |
| Read vs write gap | Majority read reviews; only a **small fraction** leave text reviews for most orders |
| Motivation | “Forget to review” and “no incentive” among top self-reported reasons |
| Behavior | Power users reorder from a **small set** of restaurants → fewer novel review moments |
| Internal anchor | Case materials reference extremes like **~1 reviewer per 100 consumers of reviews** as a magnitude check (re-validate in your narrative) |

---

## Goals, metrics, and non-goals

### Goals

- **Primary:** Increase **text review** submissions (not just star ratings).
- **Secondary:** Reduce time/friction to submit; improve completion rate; improve perceived impact of reviewing.

### Example metrics

**Functional (product/business)**

- Reviews submitted per active user / per order
- Review completion rate vs abandonment
- Time to submit a review
- % orders with text reviews (segment-scoped)
- Return visits post-delivery (proxy for prompt effectiveness)
- Review quality proxies (length, tags used, sentiment)

**Non-functional (when you specify a build)**

- Prompt and review screen load time
- Reliability of notification/reminder pipelines

### Non-goals (typical)

- Growing total orders or MAU **only** to inflate review counts
- Fixing unrelated logistics, payments, or support tooling
- Expanding beyond **Food Delivery** vertical for this milestone track
- Replacing star ratings without text (unless explicitly in scope)

---

## Competitive and inspiration landscape

Benchmarks mentioned in Milestone 1 discovery:

| Platform | Ideas relevant to Zomato |
| --- | --- |
| **Amazon** | Explains how star ratings aggregate; structured attributes |
| **Swiggy / others** | Sorting, tags, review summaries |
| **Generative AI** | Draft assists, suggestive phrases, faster input |
| **Incentives** | Loyalty/coins for UGC |
| **Impact UX** | Showing reviewers that their text helps others decide |

Official Zomato reference: [Zomato Reviews 2.0 blog](https://blog.zomato.com/reviews-2-0).

---

## Regulatory and ecosystem constraints (India)

Food delivery platforms sit at the intersection of:

- **FSSAI** registration and food safety expectations for listed restaurants
- **Consumer protection** (accurate listings, pricing, refunds)
- **Licensing** of partner restaurants
- **GST** compliance
- **Health and safety** directives (e.g. crisis-period delivery rules)

Product proposals should not assume compliance workarounds; partner-facing features need operational feasibility.

---

## Milestone arc (how this project unfolds)

| Phase | Typical deliverable |
| --- | --- |
| **Milestone 1** | Market/problem discovery, outcome mapping, feature benchmarks |
| **Milestone 2** | Segment choice, problem framing, user research synthesis |
| **Milestone 3** | Solution exploration, metrics, validation narrative |
| **Milestone 4** | PRD: solution, scope, launch readiness, risks, open questions |

This repository is the working home for those artifacts. Code, wireframes, and research links can live alongside `docs/` as the project grows.

---

## Open decisions for your team

Document answers in later milestones:

1. Which **user segment** is primary (frequency, city tier, Gold status, reviewer vs non-reviewer)?
2. What **single metric** is the success metric for your PRD?
3. Which **interventions** are in v1 (reminders, gamification, incentives, AI assist, social proof of impact)?
4. What is explicitly **out of scope** for your timeline?

---

## Raw source (`problemStatement.txt`)

_No plain-text content yet. Paste the official Next Leap / Zomato brief here to maintain a single canonical copy; this Markdown file should then be updated to match._

---

## Document maintenance

1. Add or update the brief in `problemStatement.txt`.
2. Reflect the same content in this file (tables and headings optional).
3. Record segment choice, metrics, and solution scope as they are decided in Milestones 2–4.