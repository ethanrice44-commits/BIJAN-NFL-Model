# V0.3.6.4 pregame evidence reconciliation

Use a live NFLverse capture and a normalized packet of archived official documents.

```sh
python pipeline.py --capture capture --official-evidence evidence/packet.json --output audited
```

The audit checks the collector file hashes before matching evidence by game, team, exact GSIS ID, normalized name, and position. Preserve each original document and its recorded publication and capture times. The packet records a researcher's extraction and identity mapping. URL, timestamp, and hash checks establish structure and consistency. The reviewer remains responsible for checking that the source published the recorded claim and that the player mapping is correct.

## Packet contract

The top-level JSON object contains `schema: 1` and a `documents` array. Each document has `game_id`, `team`, `kind`, `url`, `file` (relative to the packet directory), `sha256` (lowercase hex), `published_utc`, `captured_utc`, and `players`. Each player object has `player_id` (GSIS), `player_name`, `position`, and `claim`.

| Kind | Supported claims | Required source scope |
| --- | --- | --- |
| `inactives` | `INACTIVE` | An explicit game-day inactive declaration |
| `active_roster` | `ACTIVE` | A positive game-specific active designation |
| `elevation` | `ELEVATED` | A pregame practice-squad elevation for the matchup |
| `starter_announcement` | `QB1` | An explicit pregame quarterback starter announcement |
| `depth_chart` | `QB1`, `QB2`, `RB1`, `RB2` | A dated projection relevant to the matchup |

Availability and starter announcements require a publication time within 100 minutes of kickoff. Elevations and depth charts can provide context up to seven days before kickoff. Every observation requires publication at or before capture and capture before kickoff and at or before the audit time. The existing NFL.com URL allowlist applies. The packet archive stores original bytes under their SHA-256 digests.

An inactive declaration excludes the player even when a depth chart projects the player as a starter. An elevation or projected role alone leaves availability unknown. A missing NFLverse ID blocks reconciliation unless matching elevation and active observations explain the addition, in which case explicit human inclusion remains required. Contradictory availability, starter announcements, conflicting projected slots, or unresolved identities block the matchup. Simulation still requires the existing complete human review for both teams. Forecast freezes include the packet, source bytes, and audit in the existing hash manifest.

## Source coverage

Run `python scripts/probe_official_sources.py` to inspect public endpoint reachability and signals in the returned markup. The probe reports HTTP results, article publication metadata, dated elements, and player-profile links. These signals cannot establish completeness, original capture timing, GSIS identity, or starter confirmation. The selected cloud instance returned proxy HTTP 403 for NFL.com and Chiefs.com. The PR check also runs the probe from a GitHub-hosted runner.

The hosted probe received HTTP 200 from the NFL inactives index, NFL injury reports, Chiefs NFL.com roster, and the Chiefs club transaction and depth-chart pages. The sampled NFL news article URL and league roster-activations URL returned 404. In the sampled markup, the 200 responses exposed no article publication metadata or dated time elements via the probe. The roster and depth chart exposed 88 and 55 distinct profile links, respectively. These links do not resolve the GSIS crosswalk by themselves.

- NFL game-day inactives articles are candidates for explicit negatives. An omissions-based active roster requires an authoritative and complete eligible list for that particular game.
- NFL team rosters and transaction pages describe membership and moves. A season roster, activation, or elevation alone does not establish game-day participation eligibility.
- Club depth charts and NFL injury reports provide context. Depth order and injury designations do not establish activation or the starting quarterback. An explicit pregame announcement is needed to distinguish a declared QB1 from a projection.
- This release requires normalized inputs. Automatic public-page discovery, verified parser adapters, a durable official ID-to-GSIS crosswalk, and complete real-game evidence coverage remain open. No postgame participation source is used.

## Carry model baseline

The reviewed active pool determines who can receive player-level draws. The baseline ranks the lead RB by recency-weighted carries over the team's last four games, then reviewed depth rank, then GSIS ID. Missed games contribute zeros. An RB1 returning from injury can therefore rank behind RB2 on workload. Unseen RBs get the existing small positive prior. The two-stage model applies its fitted allocation to the workload-selected lead and distributes the remaining RB carries by historical share. Projected roles never enter this calculation. No coefficients, features, or carry allocation rules changed.
