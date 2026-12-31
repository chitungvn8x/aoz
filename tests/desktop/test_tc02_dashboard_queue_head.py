"""Dashboard contract against the real Scheduler, without any device input."""
from types import SimpleNamespace
from unittest.mock import MagicMock
import time
import pytest
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import ScriptTaskItem
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data


@pytest.fixture
def env(tmp_path):
    storage = EncryptedLocalStorage(storage_path=tmp_path/'isolated.enc')
    ps, ss = ProfileService(storage), ScriptService(storage)
    p = ps.create_profile(name='Farm_Phone_01', device_type='PHONE', device_id='offline-test')
    p.is_connected = True
    p.status = 'IDLE'
    a = ps.add_farm_account(p.id, 'Aphrodite', 'a', 'secret')
    b = ps.add_farm_account(p.id, 'Artemis', 'dctndg005', 'secret')
    scripts = []
    for name in ['Basic tasks', 'Once a day']:
        s = ss.create_script(name=name, schedule_mode='USER', schedule_config={'interval':5,'jitter':0})
        s.tasks = [ScriptTaskItem(task_key='commander_skill_task', enabled=True, config={})]
        storage.save_script(s)
        ss.set_profile_script_toggle(p.id, s.id, enabled=True)
        scripts.append(s)
    p.selected_account_id = None
    p.last_known_account_id = a.id
    storage.save_profile(p)
    for d in storage.list_devices():
        d.status = 'ONLINE'
        storage.save_device(d)
    scheduler = PriorityScheduler()
    engine = SimpleNamespace(scheduler=scheduler, _runners={}, _stopping_profiles=set(), is_armed=lambda _:True)
    return SimpleNamespace(storage=storage, ps=ps, ss=ss, p=p, a=a, b=b, basic=scripts[0], daily=scripts[1], scheduler=scheduler, engine=engine)


def schedule(e, account, script=None, delta=300, priority=0, source='USER', due=None):
    e.scheduler.schedule_script(e.p.id, account.id, (script or e.basic).id,
        priority_index=priority, due_timestamp=due if due is not None else time.time()+delta, source=source)


def aligned(e):
    row = build_dashboard_data(e.ps,e.ss,e.engine)['rows'][0]
    head = e.scheduler.peek_next_account(e.p.id)
    assert row['state'] == 'waiting'
    assert row['selected_account_id'] == row['account']['id'] == row['next_account_id'] == head.account_id
    assert row['account']['name'] == row['active_account_name'] == row['next_account_name']
    assert row['script'] == row['next_script_name'] == e.ss.get_script(head.script_id).name
    assert row['task'] == row['next_task_name']
    assert row['next_run_at'] == head.due_timestamp
    assert row['next'] == int(head.due_timestamp*1000)
    return row


def test_01_different_next_run(env):
    schedule(env,env.a,delta=600); schedule(env,env.b,delta=300)
    assert aligned(env)['next_account_id'] == env.b.id

def test_02_completed_account_is_not_next(env):
    schedule(env,env.b)
    assert aligned(env)['active_account_name'] == 'Artemis'

def test_03_same_account_next(env):
    schedule(env,env.a)
    assert aligned(env)['active_account_name'] == 'Aphrodite'

def test_04_multiple_scripts_one_account(env):
    schedule(env,env.b,env.basic,delta=600); schedule(env,env.b,env.daily,delta=300)
    assert aligned(env)['script'] == 'Once a day'

def test_05_cron_and_gather_fallback(env):
    env.scheduler.requeue_after_completion(env.p.id,env.a.id,env.daily.id,
        schedule_mode='USER',schedule_config={'ui_mode':'CRON','cron_times':['23:59']})
    env.scheduler.requeue_after_completion(env.p.id,env.b.id,env.basic.id,schedule_mode='GATHER')
    aligned(env)
    assert len(env.scheduler._queue) == 2

def test_06_new_due_job_while_waiting(env):
    schedule(env,env.a); aligned(env)
    schedule(env,env.b,delta=-1)
    assert aligned(env)['next_account_id'] == env.b.id

def test_07_running_to_waiting(env):
    schedule(env,env.b)
    r = SimpleNamespace(_is_executing_script=True,_is_starting_up=False,
        _current_account_id=env.a.id,_current_script_id=env.basic.id,
        _current_task_key='commander_skill_task',_task_status='RUNNING')
    env.engine._runners[env.p.id] = r
    row = build_dashboard_data(env.ps,env.ss,env.engine)['rows'][0]
    assert row['state']=='running' and row['account']['id']==env.a.id
    env.engine._runners.clear()
    assert aligned(env)['account']['id']==env.b.id

def test_08_completion_changes_order(env):
    schedule(env,env.a,delta=-1); schedule(env,env.b,delta=60)
    assert env.scheduler.pop_due_script(env.p.id).account_id==env.a.id
    env.scheduler.requeue_after_completion(env.p.id,env.a.id,env.basic.id,
        schedule_config={'interval':5,'jitter':0})
    assert aligned(env)['next_account_id']==env.b.id

def test_09_empty_queue(env):
    env.p.status='WAITING';env.storage.save_profile(env.p)
    row=build_dashboard_data(env.ps,env.ss,env.engine)['rows'][0]
    assert row['next_script_name'] in ('—', 'Chưa có lịch tiếp theo') or row['script'] is None

@pytest.mark.parametrize('first_priority,second_priority',[(5,1),(1,5),(0,0)])
def test_10_real_scheduler_equal_time_tie(env,first_priority,second_priority):
    due=time.time()+300
    schedule(env,env.a,due=due,priority=first_priority)
    schedule(env,env.b,due=due,priority=second_priority)
    shown = aligned(env)['next_account_id']
    assert env.scheduler.pop_due_script(env.p.id, due + 1).account_id == shown
