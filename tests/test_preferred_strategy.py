from configs import preferred_strategy as cfg
from core import preferred_strategy as policy
from demo.adaptive_policy import PositionReview, review_position


def test_preferred_only_market_and_negative_guard(monkeypatch):
    calls=[]
    def fake(*args, **kwargs):
        calls.append(kwargs)
        return {'action':'HOLD' if kwargs['in_position'] else 'BUY', 'signals':{}}
    monkeypatch.setattr(policy, 'decide', fake)
    adverse=[{'gate':'critical_candidate','direction':-1}]
    positive=[{'gate':'critical_candidate','direction':1}]
    assert policy.preferred_decision('X',None,{}, {},in_position=False,events=adverse)['action']=='HOLD'
    assert policy.preferred_decision('X',None,{}, {},in_position=True,events=adverse)['action']=='SELL'
    assert policy.preferred_decision('X',None,{}, {},in_position=True,events=positive)['action']=='HOLD'
    assert policy.preferred_decision('X',None,{}, {},in_position=False)['action']=='BUY'
    assert all(c['enabled_sources']==('market',) for c in calls)


def test_preferred_stop_and_expiry():
    def state():
        return PositionReview(100.,1,dict(horizon=20,expires_index=20,target_close=None))
    kw=dict(hard_stop_pct=cfg.HARD_STOP_PCT,grace_sessions=cfg.GRACE_SESSIONS)
    assert review_position(state(),89.,3,None,cfg.EXIT_POLICY,**kw) is None
    assert review_position(state(),88.,3,None,cfg.EXIT_POLICY,**kw)=='hard_loss_limit'
    assert review_position(state(),105.,20,None,cfg.EXIT_POLICY,**kw)=='thesis_expired_without_renewal'
    d=dict(action='HOLD',decision_source='market',primary_sources=['market'],signals={'market':{'signal':'BUY','risk_flags':[]}})
    s=state()
    assert review_position(s,105.,20,d,cfg.EXIT_POLICY,**kw) is None
    assert s.renewals==1


def test_preferred_metadata_matches_executed_exit_defaults():
    from inspect import signature
    from demo.backtest_adaptive_exit import replay
    params = signature(replay).parameters
    settings = cfg.settings()
    for key in ('activation_pct', 'trail_distance_pct', 'renewal_max_loss_pct'):
        assert settings[key] == params[key].default
        assert settings[key] == signature(review_position).parameters[key].default
