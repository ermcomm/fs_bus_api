"""Fleet capacities shared by capture and reporting: exact overrides, then series."""
import csv
import re
from pathlib import Path

CAPACITIES = {3: (65, 12), 4: (114, 32), 5: (79, 24), 7: (49, 12)}


def _load_vehicle_capacities():
    """Load the owner-supplied Maluti list, shipped inside the API image.

    Exact entries intentionally avoid generalising capacities to all M-series
    or 8500-series buses. M127's standing limit was corrected by the owner.
    """
    capacities = {}
    source = Path(__file__).resolve().parents[1] / 'data' / 'maluti_vehicle_capacities.csv'
    with source.open(newline='') as file:
        for row in csv.DictReader(file):
            fleet = row['fleet_number'].strip().upper()
            limits = (int(row['seating_capacity']), int(row['standing_capacity']))
            if not re.fullmatch(r'[A-Z0-9]+', fleet) or fleet in capacities or min(limits) < 0:
                raise ValueError(f'Invalid or duplicate fleet capacity entry: {fleet}')
            capacities[fleet] = limits
    return capacities


VEHICLE_CAPACITIES = _load_vehicle_capacities()


def vehicle_capacity(fleet_number):
    value = str(fleet_number or '').strip().upper()
    if value in VEHICLE_CAPACITIES:
        return VEHICLE_CAPACITIES[value]
    if not re.fullmatch(r'[3457][0-9]{3}', value):
        return None, None
    return CAPACITIES[int(value[0])]


def passenger_assessment(fleet_number, seated, standing):
    seating_capacity, standing_capacity = vehicle_capacity(fleet_number)
    known = seating_capacity is not None and seated is not None and standing is not None
    excess = (max(seated - seating_capacity, 0) + max(standing - standing_capacity, 0)) if known else None
    return {
        'seating_capacity': seating_capacity,
        'standing_capacity': standing_capacity,
        'overloaded_passengers': excess,
        'pass_': excess == 0 if known else None,
    }


def inspection_pass(inspection):
    if inspection.inspection_type == 'count':
        return passenger_assessment(inspection.fleet_number, inspection.number_seated, inspection.number_standing)['pass_']
    return inspection.pass_


def passenger_violation_sql(alias=''):
    """PostgreSQL expression equivalent to passenger_assessment; unknown is NULL.

    Alias is a developer-supplied table qualifier, never user input.
    """
    prefix = alias + '.' if alias else ''
    fleet = f'upper(btrim({prefix}fleet_number))'

    def capacity_sql(index):
        # Fleet keys are validated alphanumeric constants, never request input.
        exact = [f"WHEN {fleet} = '{key}' THEN {limits[index]}" for key, limits in VEHICLE_CAPACITIES.items()]
        series = [f"WHEN {fleet} ~ '^{key}[0-9]{{3}}$' THEN {limits[index]}" for key, limits in CAPACITIES.items()]
        return 'CASE ' + ' '.join(exact + series) + ' END'

    seat, stand = capacity_sql(0), capacity_sql(1)
    return f'(CASE WHEN {prefix}number_seated IS NOT NULL AND {prefix}number_standing IS NOT NULL THEN ({prefix}number_seated > ({seat}) OR {prefix}number_standing > ({stand})) END)'


def inspection_violation_expression(model):
    from sqlalchemy import case, literal_column
    return case(
        (model.inspection_type == 'count', literal_column(passenger_violation_sql('inspections.inspections'))),
        else_=model.pass_.is_(False),
    )
