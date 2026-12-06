"""Run the original hiredis client through the signed C socket qualification."""
from functools import partial

from tools import c_hiredis_peer, c_standard_client_node


def signed(artifact, native, output, tag, stock):
    def mode_for(case):
        return 's' if case in ('set', 'lost') else 'e'

    return c_standard_client_node.signed(artifact, native, output, stock, name='hiredis',
        mode_for=mode_for, exchange=partial(c_hiredis_peer.exchange, tag=tag),
        denied='connect-1', writes_on_lost=1, measure_case='echo')
