import r2k_kalman_filter
from r2k_kalman_filter import adapters, core, tracking


def test_package_and_submodules_can_be_imported():
    assert r2k_kalman_filter.__version__ == '0.1.0'
    assert core.__name__ == 'r2k_kalman_filter.core'
    assert adapters.__name__ == 'r2k_kalman_filter.adapters'
    assert tracking.__name__ == 'r2k_kalman_filter.tracking'
