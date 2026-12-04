"""Reconcile normalized pregame evidence without authorizing a simulation."""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd


KINDS = {
    "inactives": {"INACTIVE"},
    "active_roster": {"ACTIVE"},
    "elevation": {"ELEVATED"},
    "starter_announcement": {"QB1"},
    "depth_chart": {"QB1", "QB2", "RB1", "RB2"},
}
ROLE_POSITION = {"QB1": "QB", "QB2": "QB", "RB1": "RB", "RB2": "RB"}


def canonical_name(value):
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def timestamp(value):
    parsed = pd.Timestamp(value)
    if pd.isna(parsed) or parsed.tzinfo is None:
        raise ValueError("Evidence timestamps must include a timezone")
    return parsed.tz_convert("UTC")


def reconcile(packet_path, schedule, candidates, now, archive):
    """Read a normalized JSON packet and retain the exact bytes used in the audit."""
    packet_path = Path(packet_path).resolve()
    packet_bytes = packet_path.read_bytes()
    packet = json.loads(packet_bytes)
    if packet.get("schema") != 1 or not packet["documents"]:
        raise ValueError("Expected a nonempty official evidence packet with schema 1")

    games = {game.id: game for game in schedule.itertuples(index=False)}
    sources = {}
    observations = []
    for document in packet["documents"]:
        game = games.get(document["game_id"])
        team = document["team"]
        if game is None or team not in {game.home, game.away}:
            raise ValueError("Evidence game/team does not match capture")
        url = urlparse(document["url"])
        host = url.hostname or ""
        if url.scheme != "https" or not (host == "nfl.com" or host.endswith(".nfl.com")):
            raise ValueError("Evidence URL must use the existing NFL.com allowlist")
        source = (packet_path.parent / document["file"]).resolve()
        if packet_path.parent not in source.parents:
            raise ValueError("Evidence file must be inside the packet directory")
        contents = source.read_bytes()
        digest = hashlib.sha256(contents).hexdigest()
        if not contents or digest != document["sha256"]:
            raise ValueError("Evidence file is empty or its hash does not match")
        sources[digest] = contents

        kind = document["kind"]
        if kind not in KINDS:
            raise ValueError("Unsupported evidence kind")
        kickoff = timestamp(game.kickoff)
        published = timestamp(document["published_utc"])
        captured = timestamp(document["captured_utc"])
        age = pd.Timedelta(days=7) if kind in {"depth_chart", "elevation"} else pd.Timedelta(minutes=100)
        if not kickoff - age <= published <= captured <= now < kickoff:
            raise ValueError("Evidence is stale, future-dated, or outside the pregame window")

        for player in document["players"]:
            claim = player["claim"]
            player_id = player["player_id"]
            name = canonical_name(player["player_name"])
            position = player["position"]
            if (claim not in KINDS[kind] or not re.fullmatch(r"00-\d{7}", player_id)
                    or not name or position not in {"QB", "RB", "FB", "WR", "TE"}
                    or ROLE_POSITION.get(claim, position) != position):
                raise ValueError("Invalid player identity, position, or evidence claim")
            ids = candidates[(candidates.game_id == game.id) & (candidates.player_id == player_id)]
            exact = ids[(ids.team == team) & (ids.position == position)
                        & ids.player_name.map(canonical_name).eq(name)]
            if not ids.empty and len(ids) == len(exact) == 1:
                identity = "NFLVERSE_MATCH"
            elif ids.empty:
                identity = "MISSING_FROM_COLLECTOR"
            else:
                identity = "COLLECTOR_IDENTITY_CONFLICT"
            observations.append({"game_id": game.id, "team": team, "player_id": player_id,
                                 "name": name, "position": position, "kind": kind,
                                 "claim": claim, "identity": identity})
    if not observations:
        raise ValueError("Evidence packet has no player observations")

    rows = pd.DataFrame(observations)
    output = []
    for (game_id, team, player_id), group in rows.groupby(["game_id", "team", "player_id"]):
        claims = set(group.claim)
        active = "ACTIVE" in claims
        inactive = "INACTIVE" in claims
        projected = set(group.loc[group.kind.eq("depth_chart"), "claim"])
        announced = set(group.loc[group.kind.eq("starter_announcement"), "claim"])
        identity = group.identity.iloc[0]
        consistent = len(group[["name", "position"]].drop_duplicates()) == 1
        if identity == "MISSING_FROM_COLLECTOR" and consistent and {"ELEVATED", "ACTIVE"} <= claims:
            identity = "ELEVATED_REQUIRES_REVIEW"
        conflicts = []
        if not consistent or len(set(group.identity)) != 1 or identity in {
            "MISSING_FROM_COLLECTOR", "COLLECTOR_IDENTITY_CONFLICT"
        }:
            conflicts.append("UNRESOLVED_IDENTITY")
        provider_inactive = candidates[
            (candidates.game_id == game_id) & (candidates.team == team)
            & (candidates.player_id == player_id)
        ].availability.eq("CONFIRMED_PROVIDER_INACTIVE").any()
        if (active and inactive) or (provider_inactive and (active or announced)) or (inactive and announced):
            conflicts.append("AVAILABILITY_CONFLICT")
        if len(projected) > 1:
            conflicts.append("DEPTH_CONFLICT")
        output.append({"game_id": game_id, "team": team, "player_id": player_id,
                       "normalized_name": group.name.iloc[0], "position": group.position.iloc[0],
                       "identity": identity, "availability": "CONFLICT" if active and inactive else
                       "INACTIVE" if inactive else "ACTIVE" if active else "UNKNOWN",
                       "projected_roles": sorted(projected),
                       "announced_role": "QB1" if announced else "",
                       "elevated": "ELEVATED" in claims, "conflicts": conflicts})
    # Multiple players projected for the same slot are unresolved, even across sources.
    roles = {}
    for row in output:
        for role in row["projected_roles"]:
            roles.setdefault((row["game_id"], row["team"], role), []).append(row)
        if row["announced_role"]:
            roles.setdefault((row["game_id"], row["team"], "ANNOUNCED_QB1"), []).append(row)
    for key, entries in roles.items():
        if len(entries) > 1:
            reason = "STARTER_CONFLICT" if key[2] == "ANNOUNCED_QB1" else "DEPTH_CONFLICT"
            for row in entries:
                if reason not in row["conflicts"]:
                    row["conflicts"].append(reason)

    archive.mkdir()
    (archive / "packet.json").write_bytes(packet_bytes)
    for digest, contents in sources.items():
        (archive / digest).write_bytes(contents)
    return output
