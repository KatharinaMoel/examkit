---
title: Storage and cost
subtitle: Use A, not B, because …
covers: ["3.1", "3.2", "svc:object", "svc:block", "svc:file", "svc:archive"]
---
# Storage and cost

> Demo content. Scenario questions rarely ask "what is X?"; they ask which option fits best.
> A table "use A, not B, because" trains exactly that.

## Which storage for which job
| Job | Use | Not | Because |
|---|---|---|---|
| Photos and backups for a web app | Object storage | Block storage | Object storage grows practically without limit and is reached over the web; a block disk is tied to one server. |
| The disk of one virtual server | Block storage | Object storage | An operating system and a database need a disk with fast, small reads and writes. |
| A folder several servers share | File storage | Block storage | File storage is mounted by many servers at once; a block disk usually by one. |
| Records kept for ten years, rarely read | Archive storage | Object storage (standard) | Archive storage costs far less per month; the price is often a wait of minutes to hours to get data back. |

## Ways to pay
| Situation | Pay | Because |
|---|---|---|
| Short or unpredictable workload | On demand | No commitment; pay by the second or hour. |
| Steady workload for one to three years | Commitment for a discount | Promising steady use buys a lower price. |
| Batch jobs that may be interrupted | Spare capacity | Cheapest, but the provider can take it back at short notice. |

## Cost traps
- Resources nobody switched off keep costing money; a budget alert tells you early.
- Moving data **out** of a cloud usually costs more than moving it in.
