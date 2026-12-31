package org.personalhub.syncprobe;

import android.app.Instrumentation;
import android.os.Bundle;

/** Dedicated scratch-only probe; never loads the companion's regression tests. */
public final class ProbeInstrumentation extends Instrumentation {
    private String selectedIndex;
    private String bridgeAction;
    private String bridgeNonce;

    @Override
    public void onCreate(Bundle arguments) {
        selectedIndex = arguments == null ? null : arguments.getString("probe_index");
        bridgeAction = arguments == null ? null : arguments.getString("bridge_action");
        bridgeNonce = arguments == null ? null : arguments.getString("bridge_nonce");
        start();
    }

    @Override
    public void onStart() {
        Bundle result = new Bundle();
        String[] args = selectedIndex == null ? new String[0] : new String[] { "probe", selectedIndex };
        if (bridgeAction != null) args = new String[] { "bridge", selectedIndex, bridgeAction, bridgeNonce };
        result.putString("stream", "HUB_S0_JSON=" + ProviderProbe.report(getTargetContext(), args) + "\n");
        finish(-1, result);
    }
}
