---
title: Cloud basics
subtitle: Why the cloud, deployment and service models, who secures what
covers: ["1.1", "1.2", "1.3", "2.1", "2.2", "concept:elasticity", "concept:ha", "concept:least-privilege"]
---
# Cloud basics

> This is demo content, written for the examkit demo. A real exam's notes follow the same pattern:
> every card on the Cards tab points to a heading here or to an item of the study guide.

## Why organisations move to the cloud
- **Pay for what you use** instead of buying servers up front: costs follow use.
- **Elasticity:** add capacity when demand rises and give it back when it falls, often automatically.
- **High availability:** run the same workload in several separate data centres, so one failure does not stop it.
- **Global reach:** start in another region of the world in minutes, close to the users there.

## Deployment models
| Model | What it means | Typical reason |
|---|---|---|
| Public cloud | Everything runs at a cloud provider | Speed, no own hardware |
| Private cloud | Cloud-style operation on hardware used only by you, in your own or a hosted data centre | Rules that require dedicated hardware |
| Hybrid | Both, connected | Moving step by step; some data must stay on site |

## Service models
The more the provider runs for you, the less you have to look after.

- **IaaS** (infrastructure): you rent virtual servers, networks and disks and manage the operating system yourself.
- **PaaS** (platform): you bring the code; the provider runs servers, operating system and runtime.
- **SaaS** (software): you use a finished application; you look after your data and who may log in.

## Who secures what
The provider is responsible for the security **of** the cloud: buildings, hardware, the network between data centres.
The customer is responsible for security **in** the cloud: data, accounts, permissions, and everything they configure.
Where exactly the line runs depends on the service model:

```mermaid
flowchart TB
  subgraph C["Customer secures, always"]
    direction TB
    D["Data and who may access it"] ~~~ A["Accounts, passwords, MFA"]
  end
  subgraph M["Depends on the service model"]
    direction TB
    OS["Operating system and patches:<br/>customer in IaaS,<br/>provider in PaaS and SaaS"]
  end
  subgraph P["Provider secures, always"]
    direction TB
    H["Hardware and buildings"] ~~~ N["Network between data centres"]
  end
  C ~~~ M ~~~ P
```

## Least privilege and MFA
**Least privilege:** every person and every program gets only the permissions it needs for its job, nothing more.
**Multi-factor authentication (MFA):** a login needs a second factor besides the password, e.g. a code from an app.
Together they limit the damage of a stolen password.
