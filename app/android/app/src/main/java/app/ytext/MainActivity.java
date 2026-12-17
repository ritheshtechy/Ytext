package app.ytext;

import android.content.Intent;
import android.os.Bundle;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.PluginHandle;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(SharedTextPlugin.class);
        registerPlugin(DownloadsPlugin.class);
        super.onCreate(savedInstanceState);
        SharedTextPlugin.setPending(SharedTextPlugin.textFrom(getIntent()));
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String text = SharedTextPlugin.textFrom(intent);
        PluginHandle h = getBridge() == null ? null : getBridge().getPlugin("SharedText");
        if (h != null && h.getInstance() != null) {
            ((SharedTextPlugin) h.getInstance()).deliver(text);
        } else {
            SharedTextPlugin.setPending(text);
        }
    }
}
