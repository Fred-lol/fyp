from streamlit.testing.v1 import AppTest
from pathlib import Path
import pytest

@pytest.mark.parametrize('method', ['Credit / Debit Card','Online Banking (FPX)','DuitNow Mobile Number','E-Wallet'])
def test_checkout_ui_validation_and_single_summary(monkeypatch, method):
    import bootstrap
    import components.navigation as nav
    import services.payment_service as payment
    import services.collection_point_service as points
    import services.auth_service as auth
    import streamlit as st
    calls={'summary':0,'summary_items':[],'submit':0,'navigation':[]}
    monkeypatch.setattr(bootstrap,'bootstrap_app',lambda:None)
    monkeypatch.setattr(nav,'customer_sidebar',lambda:None)
    monkeypatch.setattr(auth,'get_user',lambda uid:{'state':'Perlis'})
    monkeypatch.setattr(points,'list_collection_points',lambda status:[{'collection_point_id':1,'point_name':'LKIM Kuala Perlis','state':'Perlis'}])
    def summary(items):
        calls['summary']+=1
        items=list(items)
        calls['summary_items'].append(items)
        quantity=float(items[0][1]) if items else 0
        return {'items':[{'product_id':1,'product_name':'Fish','quantity':quantity,'unit_price':20,'line_total':quantity*20,'stock_quantity':100,'availability_status':'Available'}] if items else [],'total_weight_kg':quantity,'total_amount':quantity*20}
    monkeypatch.setattr(payment,'checkout_summary',summary)
    def submit(*args,**kwargs):
        assert not payment.validate_payment_details(args[2],args[3])
        assert args[4]==1 and kwargs['submission_key']
        calls['submit']+=1
        return True,'Order placed successfully.',42
    monkeypatch.setattr(payment,'complete_demo_payment',submit)
    monkeypatch.setattr(st,'switch_page',lambda page:calls['navigation'].append(page))
    app=AppTest.from_file(Path('pages/payment.py').resolve())
    app.session_state['user_id']=1
    app.session_state['checkout_cart']=[(1,50)]
    app.session_state['cart']={1:50}
    app.run()
    assert not app.exception
    def press():
        next(button for button in app.button if button.label=='Place Order').click().run()
    initial_point = next(item for item in app.selectbox if item.key == 'payment_point_id')
    assert initial_point.value is None
    press()
    assert calls['submit']==0
    assert 'collection_point' in app.session_state['payment_errors']
    method_keys = {
        'Credit / Debit Card': 'card',
        'Online Banking (FPX)': 'fpx',
        'DuitNow Mobile Number': 'duitnow',
        'E-Wallet': 'wallet',
    }
    app.button(key=f"payment_method_select_{method_keys[method]}").click().run()
    app.selectbox(key='payment_point_id').set_value(1).run()
    assert 'collection_point' not in app.session_state['payment_errors']
    press()
    if method=='Online Banking (FPX)':
        assert 'bank' in app.session_state['payment_errors']
        app.selectbox(key='payment_bank').set_value('Maybank2u')
    elif method=='E-Wallet':
        app.selectbox(key='payment_wallet').set_value('Boost')
        app.text_input(key='payment_wallet_mobile').set_value('011123')
        press()
        assert 'mobile' in app.session_state['payment_errors']
        app.text_input(key='payment_wallet_mobile').set_value('01112345678')
    elif method=='DuitNow Mobile Number':
        assert 'mobile' in app.session_state['payment_errors']
        app.text_input(key='payment_duitnow_mobile').set_value('01112345678')
    elif method=='Credit / Debit Card':
        assert {'cardholder','card_number','expiry','cvv'} <= set(app.session_state['payment_errors'])
        labels = {item.label for item in app.text_input}
        assert {'Cardholder name', 'Card number', 'Expiry (MM/YY)', 'CVV'} <= labels
        assert not any('Test' in label for label in labels)
        app.text_input(key='payment_cardholder').set_value('Test Customer')
        app.text_input(key='payment_card_number').set_value('4242 4242 4242 4242')
        app.text_input(key='payment_expiry').set_value('12/29')
        app.text_input(key='payment_cvv').set_value('123')
    press()
    assert not app.exception
    assert calls['submit']==1 and calls['summary']==1
    assert calls['navigation']==['pages/payment_success.py']
    assert app.session_state['cart']=={}


def test_checkout_uses_current_cart_instead_of_stale_checkout_copy(monkeypatch):
    import bootstrap
    import components.navigation as nav
    import services.payment_service as payment
    import services.collection_point_service as points
    import services.auth_service as auth
    import streamlit as st
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(bootstrap,'bootstrap_app',lambda:None)
    monkeypatch.setattr(nav,'customer_sidebar',lambda:None)
    monkeypatch.setattr(auth,'get_user',lambda uid:{'state':'Perlis'})
    monkeypatch.setattr(points,'list_collection_points',lambda status:[{'collection_point_id':1,'point_name':'LKIM Kuala Perlis','state':'Perlis'}])
    queried=[]
    def summary(items):
        items=list(items)
        queried.append(items)
        quantity=float(items[0][1]) if items else 0
        return {'items':[{'product_id':1,'product_name':'Fish','quantity':quantity,'unit_price':20,'line_total':quantity*20,'stock_quantity':100,'availability_status':'Available'}] if items else [],'total_weight_kg':quantity,'total_amount':quantity*20}
    monkeypatch.setattr(payment,'checkout_summary',summary)
    monkeypatch.setattr(st,'switch_page',lambda page:None)
    app=AppTest.from_file(Path('pages/payment.py').resolve())
    app.session_state['user_id']=1
    app.session_state['cart']={1:50.5}
    app.session_state['checkout_cart']=[(1,50.0)]
    app.run()

    assert not app.exception
    assert app.session_state['checkout_cart']==[(1,50.5)]
    assert app.session_state['checkout_snapshot']['items'][0]['quantity']==50.5
    assert app.session_state['checkout_snapshot']['items'][0]['line_total']==1010.0
    assert app.session_state['checkout_snapshot']['total_amount']==1010.0
    assert queried==[[(1,50.5)]]


@pytest.mark.parametrize('customer_state', ['Perlis', 'Pulau Pinang', 'Kedah'])
def test_checkout_lists_same_available_points_for_every_customer_state(monkeypatch, customer_state):
    import bootstrap
    import components.navigation as nav
    import services.payment_service as payment
    import services.collection_point_service as points
    import streamlit as st

    monkeypatch.setattr(bootstrap, 'bootstrap_app', lambda: None)
    monkeypatch.setattr(nav, 'customer_sidebar', lambda: None)
    available_points = [
        {'collection_point_id': 1, 'point_name': 'Kuala Perlis Point', 'state': 'Perlis', 'status': 'Available'},
        {'collection_point_id': 2, 'point_name': 'Penang Point', 'state': 'Pulau Pinang', 'status': 'Available'},
        {'collection_point_id': 3, 'point_name': 'Kedah Point', 'state': 'Kedah', 'status': 'Available'},
    ]
    monkeypatch.setattr(points, 'list_collection_points', lambda status: available_points)
    monkeypatch.setattr(payment, 'checkout_summary', lambda items: {
        'items': [{'product_id': 1, 'product_name': 'Fish', 'quantity': 50.0,
                   'unit_price': 20, 'line_total': 1000, 'stock_quantity': 100,
                   'availability_status': 'Available'}],
        'total_weight_kg': 50.0,
        'total_amount': 1000,
    })
    monkeypatch.setattr(st, 'switch_page', lambda page: None)
    app = AppTest.from_file(Path('pages/payment.py').resolve())
    app.session_state['user_id'] = {'Perlis': 21, 'Pulau Pinang': 22, 'Kedah': 23}[customer_state]
    app.session_state['cart'] = {1: 50.0}
    app.run()

    assert not app.exception
    selector = next(item for item in app.selectbox if item.key == 'payment_point_id')
    assert selector.value is None
    assert set(selector.options) == {
        'Kuala Perlis Point - Perlis', 'Penang Point - Pulau Pinang', 'Kedah Point - Kedah'
    }


def test_checkout_refreshes_stale_point_snapshot_and_preserves_valid_selection(monkeypatch):
    import bootstrap
    import components.navigation as nav
    import services.collection_point_service as points
    import services.payment_service as payment
    import streamlit as st

    monkeypatch.setattr(bootstrap, 'bootstrap_app', lambda: None)
    monkeypatch.setattr(nav, 'customer_sidebar', lambda: None)
    current_points = [
        {'collection_point_id': 1, 'point_name': 'Perlis Point', 'state': 'Perlis', 'status': 'Available'},
        {'collection_point_id': 2, 'point_name': 'New Penang Point', 'state': 'Pulau Pinang', 'status': 'Available'},
    ]
    queries = []
    monkeypatch.setattr(points, 'list_collection_points', lambda status: queries.append(status) or current_points)
    summary = {
        'items': [{'product_id': 1, 'product_name': 'Fish', 'quantity': 50.0,
                   'unit_price': 20.0, 'line_total': 1000.0, 'stock_quantity': 100.0,
                   'availability_status': 'Available'}],
        'total_weight_kg': 50.0,
        'total_amount': 1000.0,
    }
    monkeypatch.setattr(payment, 'checkout_summary', lambda items: summary)
    monkeypatch.setattr(st, 'switch_page', lambda page: None)
    app = AppTest.from_file(Path('pages/payment.py').resolve())
    app.session_state['user_id'] = 1
    app.session_state['cart'] = {1: 50.0}
    app.session_state['checkout_fingerprint'] = (1, ((1, 50.0),))
    app.session_state['checkout_snapshot'] = summary
    app.session_state['checkout_token'] = 'existing-checkout'
    app.session_state['checkout_points'] = [current_points[0]]
    app.session_state['_checkout_points_loaded_at'] = -100000.0
    app.session_state['payment_point_id'] = 1
    app.session_state['payment_errors'] = {}

    app.run()

    assert not app.exception
    assert queries == ['Available']
    selector = next(item for item in app.selectbox if item.key == 'payment_point_id')
    assert set(selector.options) == {'Perlis Point - Perlis', 'New Penang Point - Pulau Pinang'}
    assert selector.value == 1
