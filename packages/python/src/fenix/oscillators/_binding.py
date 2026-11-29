"""Resolve the two fixed oscillator templates against explicit local source IDs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ._wire import THREE, OscillatorValidationError, require

INDICES = (1, 2, 3)
GATE_RATES = {
    "basal": ("b", "basal"),
    "induced": ("h", "repressed"),
    "mrna_decay": ("gm", "mrna_decay"),
    "translation": ("beta", "translation"),
    "protein_decay": ("gp", "protein_decay"),
    "threshold": ("K", None),
    "hill_n": ("n", None),
}
ENDPOINT_FIELDS = ("owner", "species", "port")


def unique(rows: list[dict[str, Any]], key: str, path: str) -> None:
    require(len({row[key] for row in rows}) == len(rows), "DUPLICATE_ID", path)


def _endpoint(value: dict[str, str]) -> tuple[str, str, str]:
    return (value["owner"], value["species"], value["port"])


def state_owner(state: str, community: bool) -> str:
    if not community:
        return "cell"
    if state.startswith("e"):
        return "medium"
    return "strain" + state[1]


def state_scope(owner: str) -> str:
    return "environment_total" if owner == "medium" else "representative_cell"


@dataclass
class Bindings:
    owners: dict[str, dict[str, Any]]
    parameters: dict[str, dict[str, Any]]
    ports: dict[tuple[str, str, str], tuple[str, str]]
    amounts: dict[str, dict[str, str]]
    reactions: dict[str, dict[str, str]]

    def state(self, endpoint: dict[str, str], kind: str, path: str) -> str:
        target = self.ports.get(_endpoint(endpoint))
        if target is None or target[1] != kind:
            raise OscillatorValidationError(
                "BINDINGS", path, "unresolved or incorrectly typed endpoint"
            )
        return target[0]


def design_bindings(content: dict[str, Any]) -> Bindings:
    community = content["template"] == THREE
    source_owners, source_parameters = content["owners"], content["parameters"]
    unique(source_owners, "id", "/content/owners")
    unique(source_parameters, "id", "/content/parameters")
    bindings = Bindings(
        owners={owner["role"]: owner for owner in source_owners},
        parameters={param["role"]: param for param in source_parameters},
        ports={},
        amounts={},
        reactions={},
    )
    parameter_roles = {p["id"]: p["role"] for p in source_parameters}

    for owner_index, owner in enumerate(source_owners):
        owner_path = f"/content/owners/{owner_index}/species"
        unique(owner["species"], "id", owner_path)
        for species_index, species in enumerate(owner["species"]):
            unique(species["ports"], "id", f"{owner_path}/{species_index}/ports")
            for port in species["ports"]:
                address = (owner["id"], species["id"], port["id"])
                bindings.ports[address] = (species["role"], port["kind"])
                if port["kind"] == "molecular_count":
                    bindings.amounts[species["role"]] = dict(
                        zip(ENDPOINT_FIELDS, address, strict=True)
                    )

    def record(
        reaction: str, collection: str, function: dict[str, Any], role: str
    ) -> None:
        require(
            reaction not in bindings.reactions, "BINDINGS", "/content/" + collection
        )
        bindings.reactions[reaction] = {
            "fir_reaction": reaction,
            "source_collection": collection,
            "source_function": function["id"],
            "source_role": role,
        }

    gates_path = "/content/gates"
    unique(content["gates"], "id", gates_path)
    for gate in content["gates"]:
        i = int(gate["role"][1])
        prev = (i + 1) % 3 + 1
        sensor = f"a{i}{prev}" if community else f"p{prev}"
        for field, kind, role in (
            ("transcript", "molecular_count", f"m{i}"),
            ("protein", "molecular_count", f"p{i}"),
            ("sensor", "density_out", sensor),
        ):
            require(
                bindings.state(gate[field], kind, gates_path) == role,
                "BINDINGS",
                gates_path,
            )
        for name, (parameter, reaction) in GATE_RATES.items():
            require(
                parameter_roles.get(gate["parameters"][name]) == f"{parameter}{i}",
                "BINDINGS",
                gates_path,
            )
            if reaction is not None:
                record(f"{reaction}{i}", "gates", gate, name)

    synthesis_path = "/content/signal_synthesis"
    unique(content["signal_synthesis"], "id", synthesis_path)
    for function in content["signal_synthesis"]:
        protein = bindings.state(
            function["catalyst"], "molecular_count", synthesis_path
        )
        target = bindings.state(function["target"], "molecular_count", synthesis_path)
        signal = protein[1]
        require(
            protein.startswith("p")
            and target == f"a{signal}{signal}"
            and parameter_roles.get(function["rate"]) == f"sigma{signal}",
            "BINDINGS",
            synthesis_path,
        )
        record(f"synthesis{signal}", "signal_synthesis", function, "synthesis")

    loss_path = "/content/signal_losses"
    unique(content["signal_losses"], "id", loss_path)
    for function in content["signal_losses"]:
        target = bindings.state(function["target"], "molecular_count", loss_path)
        prefix, reaction = (
            ("ga", "signal_decay") if target.startswith("a") else ("ge", "medium_decay")
        )
        require(
            target.startswith(("a", "e"))
            and parameter_roles.get(function["rate"]) == prefix + target[1:],
            "BINDINGS",
            loss_path,
        )
        record(reaction + target[1:], "signal_losses", function, "loss")

    transport_path = "/content/transport"
    unique(content["transport"], "id", transport_path)
    for function in content["transport"]:
        start = bindings.state(function["source"], "transport_out", transport_path)
        finish = bindings.state(function["target"], "transport_in", transport_path)
        exporting = start.startswith("a")
        cell, medium = (start, finish) if exporting else (finish, start)
        suffix = cell[1:]
        prefix, direction = ("out", "export") if exporting else ("in", "import")
        require(
            cell.startswith("a")
            and medium == "e" + suffix[-1]
            and parameter_roles.get(function["rate"]) == prefix + suffix,
            "BINDINGS",
            transport_path,
        )
        record(direction + suffix, "transport", function, direction)

    return bindings


@dataclass
class Assignments:
    populations: dict[str, int]
    parameters: dict[str, float]
    initials: dict[str, float]
    observables: list[dict[str, str]]


def experiment_assignments(content: dict[str, Any], design: Bindings) -> Assignments:
    populations_path = "/content/populations"
    unique(content["populations"], "owner", populations_path)
    strain_ids = {
        owner["id"]: role
        for role, owner in design.owners.items()
        if role.startswith("strain")
    }
    require(
        {row["owner"] for row in content["populations"]} == strain_ids.keys(),
        "BINDINGS",
        populations_path,
    )
    populations = {
        strain_ids[row["owner"]]: row["value"] for row in content["populations"]
    }

    params_path = "/content/parameters"
    unique(content["parameters"], "parameter", params_path)
    source_parameters = {p["id"]: p for p in design.parameters.values()}
    require(
        {row["parameter"] for row in content["parameters"]} == source_parameters.keys(),
        "BINDINGS",
        params_path,
    )
    parameters = {}
    for index, row in enumerate(content["parameters"]):
        declaration = source_parameters[row["parameter"]]
        path = f"{params_path}/{index}"
        require(row["unit"] == declaration["unit"], "UNITS", path + "/unit")
        role, value = declaration["role"], float(row["value"])
        if role.startswith("K"):
            require(value > 0, "SCHEMA", path + "/value")
        if role.startswith("n"):
            require(value.is_integer() and 1 <= value <= 4, "SCHEMA", path + "/value")
        parameters[role] = value

    counts_path = "/content/initial_counts"
    initials: dict[str, float] = {}
    for index, row in enumerate(content["initial_counts"]):
        state = design.state(
            row["target"], "molecular_count", f"{counts_path}/{index}/target"
        )
        require(state not in initials, "DUPLICATE_ID", counts_path)
        initials[state] = float(row["value"])
    require(initials.keys() == design.amounts.keys(), "BINDINGS", counts_path)

    observables_path = "/content/observables"
    unique(content["observables"], "id", observables_path)
    observables = []
    for index, row in enumerate(content["observables"]):
        state = design.state(
            row["target"], "molecular_count", f"{observables_path}/{index}/target"
        )
        owner = state_owner(state, bool(strain_ids))
        observables.append(
            {
                "id": row["id"],
                "state": state,
                "owner": owner,
                "scope": state_scope(owner),
                "unit": "molecule",
            }
        )

    return Assignments(populations, parameters, initials, observables)
