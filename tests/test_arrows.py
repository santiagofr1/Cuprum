"""The current arrows kept with a density map (cuprum/checks/maps.py)."""
import numpy as np

from cuprum.checks.maps import arrows


def test_arrows_are_few_on_the_copper_and_along_the_current():
    valid = np.zeros((200, 300), bool)
    valid[50:60, 10:290] = True                             # a trace along +x
    valid[60:150, 280:290] = True                           # and down along +y
    jx = np.where(valid, 2.0, 0.0)
    jy = np.zeros_like(jx)
    jx[60:150], jy[60:150] = 0.0, np.where(valid[60:150], 2.0, 0.0)
    got = arrows(jx, jy, valid, 5.0, 7.0, 0.2, limit=20)
    assert 0 < len(got["points"]) <= 20 and got["step"] >= 0.6
    for x, y, u, v in got["points"]:
        assert valid[round((y - 7.0) / 0.2), round((x - 5.0) / 0.2)]
        assert u >= 0 and v >= 0 and 0 < u + v <= 2.001


def test_no_arrows_where_nothing_flows():
    valid = np.ones((10, 10), bool)
    zero = np.zeros((10, 10))
    assert arrows(zero, zero, valid, 0, 0, 0.2) is None
    assert arrows(zero, zero, ~valid, 0, 0, 0.2) is None
