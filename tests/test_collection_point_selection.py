from contextlib import contextmanager

import pytest


class Result:
    def __init__(self, row=None, *, rows=None, rowcount=1, lastrowid=None):
        self.row = row
        self.rows = rows if rows is not None else ([] if row is None else [row])
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class CheckoutConnection:
    def __init__(self, customer_state, point):
        self.customer = {
            'user_id': 7, 'role': 'Customer', 'status': 'Active',
            'state': customer_state, 'city': 'Customer City',
        }
        self.point = point
        self.order_insert = None
        self.history_insert = None

    def execute(self, sql, params=()):
        compact = ' '.join(sql.split())
        if compact.startswith('SELECT * FROM users WHERE'):
            return Result(self.customer)
        if compact.startswith('SELECT * FROM seafood_products WHERE'):
            product = {
                'product_id': 4, 'product_name': 'Test Fish', 'unit': 'kg',
                'unit_price': 20.0, 'stock_quantity': 200.0,
                'availability_status': 'Available',
            }
            return Result(product, rows=[product])
        if compact.startswith('SELECT * FROM collection_points WHERE'):
            return Result(self.point)
        if compact.startswith('INSERT INTO seafood_orders'):
            self.order_insert = params
            return Result(lastrowid=81)
        if compact.startswith('INSERT INTO order_status_history'):
            self.history_insert = params
        return Result()


class AssignmentConnection:
    def __init__(self):
        self.update = None

    def execute(self, sql, params=()):
        if sql.lstrip().startswith('UPDATE seafood_orders'):
            self.update = params
            return Result(rowcount=1)
        return Result()


@pytest.mark.parametrize(
    'customer_state,point_state,expected_assignment',
    [
        ('Perlis', 'Johor', 'Customer Selected'),
        ('Pulau Pinang', 'Kedah', 'Customer Selected'),
        ('Kedah', 'Perlis', 'Local Pickup'),
    ],
)
def test_order_fulfilment_uses_selected_point_not_customer_location(
    monkeypatch, customer_state, point_state, expected_assignment
):
    from services import order_service

    point = {
        'collection_point_id': 12, 'point_name': f'{point_state} Collection Point',
        'state': point_state, 'status': 'Available',
    }
    conn = CheckoutConnection(customer_state, point)

    @contextmanager
    def session():
        yield conn

    monkeypatch.setattr(order_service, 'initialize_schema', lambda: None)
    monkeypatch.setattr(order_service, 'db_session', session)

    ok, message, order_id = order_service.place_order(7, [(4, 50)], collection_point_id=12)

    assert ok, message
    assert order_id == 81
    assert conn.order_insert == (7, 12, point['point_name'], expected_assignment)
    assert conn.history_insert[1] == 'Pending'
    assert point['point_name'] in conn.history_insert[3]


def test_order_creation_requires_an_explicit_collection_point(monkeypatch):
    from services import order_service

    conn = CheckoutConnection('Perlis', {
        'collection_point_id': 12, 'point_name': 'Point', 'state': 'Kedah',
        'status': 'Available',
    })

    @contextmanager
    def session():
        yield conn

    monkeypatch.setattr(order_service, 'initialize_schema', lambda: None)
    monkeypatch.setattr(order_service, 'db_session', session)

    ok, message, order_id = order_service.place_order(7, [(4, 50)])

    assert not ok
    assert message == 'Select an available collection point before payment.'
    assert order_id is None
    assert conn.order_insert is None


def test_staff_reassignment_is_not_restricted_by_customer_state(monkeypatch):
    from services import order_service

    conn = AssignmentConnection()
    point = {
        'collection_point_id': 18, 'point_name': 'Johor Collection Point',
        'state': 'Johor', 'status': 'Available',
    }

    @contextmanager
    def session():
        yield conn

    monkeypatch.setattr(order_service, 'get_collection_point', lambda point_id: point)
    monkeypatch.setattr(order_service, 'db_session', session)

    ok, message = order_service.set_collection_point(91, 18, updated_by=4)

    assert ok, message
    assert conn.update == (18, 'Johor Collection Point', 'Staff Override', 91)
