package app.ytext;

import android.content.Intent;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/** Hands a link shared to YText (Share menu or an opened YouTube link) to the page. */
@CapacitorPlugin(name = "SharedText")
public class SharedTextPlugin extends Plugin {
    private static String pending;

    /** Called by MainActivity for the intent that started the app and for later ones. */
    static String textFrom(Intent intent) {
        if (intent == null) return null;
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            CharSequence t = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
            return t == null ? null : t.toString();
        }
        if (Intent.ACTION_VIEW.equals(intent.getAction()) && intent.getData() != null) {
            return intent.getData().toString();
        }
        return null;
    }

    void deliver(String text) {
        if (text == null) return;
        if (hasListeners("shared")) {
            JSObject o = new JSObject();
            o.put("text", text);
            notifyListeners("shared", o);
        } else {
            pending = text;
        }
    }

    static void setPending(String text) {
        if (text != null) pending = text;
    }

    /** The page asks once at start-up for a link that opened the app. */
    @PluginMethod
    public void get(PluginCall call) {
        JSObject o = new JSObject();
        o.put("text", pending);
        pending = null;
        call.resolve(o);
    }
}
