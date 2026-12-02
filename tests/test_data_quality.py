import pytest
from nexus.data_quality import audit
from nexus.providers import ProviderUnavailable

def data(times):
    return 'time,open,high,low,close,volume\n'+'\n'.join(t+',100,101,99,100,1000' for t in times)
def check(times,exchange='XNYS',label='open'):
    pytest.importorskip('exchange_calendars')
    return audit(data(times),'fixture',exchange,5,label)
def test_calendar_regular_gaps_and_holidays():
    times=['2025-01-02T14:30:00+00:00','2025-01-02T14:35:00+00:00','2025-01-02T14:40:00+00:00']
    assert check(times)['calendar_pass']
    r=check([times[0],times[2]]);assert r['missing_count']==1 and not r['calendar_pass']
    r=check(['2025-07-04T14:30:00+00:00']);assert r['unexpected_count']==1
    r=check(['2025-12-26T14:30:00+00:00'],'XTSE');assert r['unexpected_count']==1
def test_early_close_dst_and_timestamp_labels():
    # July 3 2025 NYSE early close at 13:00 Eastern / 17:00 UTC.
    assert check(['2025-07-03T16:55:00+00:00'])['calendar_pass']
    assert not check(['2025-07-03T17:00:00+00:00'])['calendar_pass']
    assert check(['2025-07-03T17:00:00+00:00'],label='close')['calendar_pass']
    assert check(['2025-07-02T13:30:00+00:00'])['calendar_pass']
def test_claimed_adjustment_source_required():
    with pytest.raises(ValueError,match='adjustment source'):
        audit(data(['2025-01-02T14:30:00+00:00']),'fixture','XNYS',5,adjustment_policy='provider_adjusted')
