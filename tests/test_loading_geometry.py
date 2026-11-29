"""Display-only geometry checks; these never generate or modify a plan."""
import ast
from copy import deepcopy
from pathlib import Path

import pytest

from services.loading_geometry import loading_geometry_metrics


def plan_fixture():
    return dict(internal_length=200., internal_width=120., internal_height=120., max_weight=1000.,
                # Deliberately stale saved totals must not drive the viewer.
                total_weight=999., remaining_weight_capacity=1., space_utilization=99.,
                placements=[dict(x=130., y=0., z=0., placed_length=70., placed_width=40.,
                                 placed_height=35., loaded_weight=470.)])


def test_weight_is_separate_from_physical_volume_and_uses_saved_profile():
    plan = plan_fixture()
    original = deepcopy(plan)
    metrics = loading_geometry_metrics(plan)
    assert metrics['loaded_weight'] == 470
    assert metrics['remaining_weight'] == 530
    assert metrics['weight_utilization'] == 47
    assert metrics['used_volume_cm3'] == 98000
    assert metrics['cargo_volume_cm3'] == 2880000
    assert metrics['remaining_volume_cm3'] == 2782000
    assert metrics['volume_utilization'] == pytest.approx(3.4027777778)
    assert plan == original


@pytest.mark.parametrize('length,width,height,payload', [
    (200,120,120,1000), (290,160,160,1000), (500,220,220,3000),
    # Preserve even a suspicious historical profile: do not invent dimensions.
    (1000,1000,1000,3000),
])
def test_individual_lorry_dimensions_not_inferred_from_payload(length,width,height,payload):
    plan = plan_fixture()
    plan.update(internal_length=length,internal_width=width,internal_height=height,max_weight=payload)
    result = loading_geometry_metrics(plan)
    assert result['cargo_volume_cm3'] == length*width*height
    assert result['remaining_weight'] == payload-470


@pytest.mark.parametrize('field,value', [('internal_length',0),('internal_width',None),
    ('internal_height',float('nan')),('max_weight',-1)])
def test_no_fallback_geometry_for_missing_or_invalid_profile(field,value):
    plan=plan_fixture(); plan[field]=value
    with pytest.raises(ValueError): loading_geometry_metrics(plan)


@pytest.mark.parametrize('changes,match', [
    ({'x':131},'outside'), ({'y':-1},'non-negative'),
    ({'placed_length':0},'positive'), ({'z':float('inf')},'finite'),
    ({'loaded_weight':1001},'capacity'),
])
def test_corrupt_placement_is_not_displayed_as_valid(changes,match):
    plan=plan_fixture(); plan['placements'][0].update(changes)
    with pytest.raises(ValueError, match=match): loading_geometry_metrics(plan)


def test_overlapping_placements_are_detected():
    plan=plan_fixture(); plan['placements'].append(deepcopy(plan['placements'][0]))
    with pytest.raises(ValueError,match='overlap'): loading_geometry_metrics(plan)


def test_preview_retains_payload_and_exact_coordinates():
    source=ast.parse(Path('pages/loading_visualization.py').read_text(encoding='utf-8'))
    adapter=next(n for n in source.body if isinstance(n,ast.FunctionDef) and n.name=='_preview_as_plan')
    namespace={}
    exec(compile(ast.Module(body=[adapter],type_ignores=[]),'<active preview adapter>','exec'),namespace)
    original=plan_fixture()
    result=dict(lorry=dict(original,plate_number='H1'),metrics=dict(space_utilization=3.4,
                total_weight=470,remaining_weight_capacity=530),placements=original['placements'],order_ids=[1])
    adapted=namespace['_preview_as_plan'](result)
    assert adapted['max_weight']==1000
    assert adapted['placements'] is original['placements']
    assert loading_geometry_metrics(adapted)['remaining_weight']==530


@pytest.mark.parametrize('theme', ['Light', 'Dark', 'System'])
def test_active_page_renders_geometry_and_separate_capacity_cards(monkeypatch, theme):
    from streamlit.testing.v1 import AppTest
    import bootstrap
    import components.navigation as navigation
    import services.optimization_service as service
    import streamlit.components.v1 as components

    plan=plan_fixture()
    plan.update(plan_id=1,plate_number='H1',orders=[{'order_id':1}],validation_result='Valid')
    plan['placements'][0].update(placement_id=1,order_id=1,box_profile_id=1,box_instance=1,
        box_label='B1',box_name='Insulated box',capacity_litre=50,sequence_number=1,
        orientation='70 x 40 x 35')
    monkeypatch.setattr(bootstrap,'bootstrap_app',lambda:None)
    monkeypatch.setattr(navigation,'staff_sidebar',lambda **kwargs:None)
    monkeypatch.setattr(navigation,'require_staff',lambda:None)
    monkeypatch.setattr(service,'list_plans',lambda:[plan])
    monkeypatch.setattr(service,'get_plan',lambda pid:plan)
    scenes=[]
    monkeypatch.setattr(components,'html',lambda html,**kwargs:scenes.append(html))
    app=AppTest.from_file(Path('pages/loading_visualization.py').resolve())
    app.session_state['theme_preference']=theme
    app.run(timeout=15)
    assert not app.exception
    assert len(scenes)==1
    assert 'function fitLoadingCamera' in scenes[0]
    assert 'new THREE.BoxGeometry(L,H,W)' in scenes[0]
    assert 'new THREE.BoxGeometry(b.l,b.h,b.w)' in scenes[0]
    assert 'mesh.position.set(b.x+b.l/2,b.z+b.h/2,b.y+b.w/2)' in scenes[0]
    rendered='\n'.join(element.proto.body for element in app.get('html'))
    assert 'Volume Used' in rendered and '3.4%' in rendered
    assert 'Weight Capacity Used' in rendered and '47.0%' in rendered
    assert '530.0 kg' in rendered and '200 × 120 × 120 cm' in rendered
