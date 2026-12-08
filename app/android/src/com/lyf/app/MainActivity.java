package com.lyf.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLDecoder;

import org.json.JSONObject;

/**
 * 聊愈有方 · 手机壳。
 *
 * 就是一个全屏 WebView，指向后端（默认 http://100.81.23.253:9740）。
 * 单独做成 App 的原因：浏览器里 http 页面拿不到摄像头/麦克风、文件选择器体验差、
 * 每次都要敲 IP。壳里只要把这几件事做对，剩下的界面全走后端。
 */
public class MainActivity extends Activity {

    private static final String PREFS = "lyf";
    private static final String KEY_BASE = "base_url";
    private static final String DEFAULT_BASE = "http://100.81.23.253:9740";
    private static final int REQ_FILE = 1001;
    private static final int REQ_MIC = 1002;
    private static final int REQ_MIC_JS = 1003;

    /** 语音：直接录 16 kHz / 单声道 / 16 bit PCM，正好是 /api/stt 要的格式。 */
    private static final int VOICE_RATE = 16000;
    private static final int VOICE_MAX_MS = 60000;

    private WebView web;
    private ProgressBar bar;
    private LinearLayout errorBox;
    private TextView errorText;
    private EditText baseInput;

    private String base = DEFAULT_BASE;
    private boolean mainFrameFailed = false;
    private ValueCallback<Uri[]> pendingFiles;
    private PermissionRequest pendingPerm;

    private volatile boolean recording = false;
    private AudioRecord recorder;
    private long recStarted = 0L;

    private final Handler ui = new Handler(Looper.getMainLooper());

    // ------------------------------------------------------------ 生命周期

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        base = normalise(prefs().getString(KEY_BASE, DEFAULT_BASE));

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.WHITE);
        setContentView(root, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        web = new WebView(this);
        web.setBackgroundColor(Color.WHITE);
        root.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        bar.setVisibility(View.GONE);
        FrameLayout.LayoutParams barLp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(3));
        barLp.gravity = Gravity.TOP;
        root.addView(bar, barLp);

        errorBox = buildErrorBox();
        root.addView(errorBox, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setSupportMultipleWindows(false);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        s.setUserAgentString(s.getUserAgentString() + " LyfApp/1.0");

        // 语音：页面里点 🎤 时 app.js 发现 window.LYF 就走这里，原生录音 + 上传，
        // 因为 http 页面在 WebView 里也拿不到 navigator.mediaDevices。
        web.addJavascriptInterface(new VoiceBridge(), "LYF");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                return handleUrl(req.getUrl().toString());
            }

            @Override
            @SuppressWarnings("deprecation")
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                return handleUrl(url);
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                bar.setVisibility(View.GONE);
                if (!mainFrameFailed) {
                    errorBox.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req != null && req.isForMainFrame()) {
                    mainFrameFailed = true;
                    showError(String.valueOf(err == null ? "未知错误" : err.getDescription()));
                }
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView v, int progress) {
                bar.setProgress(progress);
                bar.setVisibility(progress < 100 ? View.VISIBLE : View.GONE);
            }

            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb,
                                             FileChooserParams params) {
                if (pendingFiles != null) {
                    pendingFiles.onReceiveValue(null);
                }
                pendingFiles = cb;
                try {
                    Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                    i.addCategory(Intent.CATEGORY_OPENABLE);
                    i.setType("*/*");
                    String[] types = params == null ? null : params.getAcceptTypes();
                    if (types != null && types.length > 0) {
                        i.putExtra(Intent.EXTRA_MIME_TYPES, types);
                    }
                    startActivityForResult(Intent.createChooser(i, "选择文件"), REQ_FILE);
                    return true;
                } catch (ActivityNotFoundException e) {
                    pendingFiles = null;
                    toast("没有可用的文件管理器");
                    return false;
                }
            }

            @Override
            public void onPermissionRequest(PermissionRequest req) {
                boolean wantMic = false;
                for (String r : req.getResources()) {
                    if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)) {
                        wantMic = true;
                    }
                }
                if (!wantMic) {
                    req.deny();
                    return;
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                        == PackageManager.PERMISSION_GRANTED) {
                    req.grant(req.getResources());
                } else {
                    pendingPerm = req;
                    requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC);
                }
            }
        });

        web.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String ua, String disposition,
                                        String mime, long size) {
                if (url != null && url.contains("/api/report")) {
                    downloadReport(url);
                } else {
                    openExternal(url);
                }
            }
        });

        // 长按页面 → 设置（改服务器地址 / 清缓存），不必重装
        web.setOnLongClickListener(new View.OnLongClickListener() {
            @Override
            public boolean onLongClick(View v) {
                showMenu();
                return true;
            }
        });

        load();
    }

    @Override
    public void onBackPressed() {
        if (web != null) {
            if (errorBox.getVisibility() == View.VISIBLE) {
                errorBox.setVisibility(View.GONE);
                return;
            }
            if (web.canGoBack()) {
                web.goBack();
                return;
            }
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        recording = false;      // 页面被销毁时别让麦克风一直开着
        if (web != null) {
            web.setWebChromeClient(null);
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        if (code == REQ_FILE) {
            if (pendingFiles != null) {
                pendingFiles.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
                pendingFiles = null;
            }
            return;
        }
        super.onActivityResult(code, result, data);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        if (code == REQ_MIC_JS) {
            boolean granted = results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED;
            if (granted) {
                startRecord();
            } else {
                toast("没给麦克风权限，语音用不了");
                callVoice(null, "没给麦克风权限，语音用不了");
            }
            return;
        }
        if (code == REQ_MIC && pendingPerm != null) {
            boolean ok = results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED;
            if (ok) {
                pendingPerm.grant(pendingPerm.getResources());
            } else {
                pendingPerm.deny();
                toast("没给麦克风权限，语音用不了");
            }
            pendingPerm = null;
            return;
        }
        super.onRequestPermissionsResult(code, perms, results);
    }

    // ------------------------------------------------------------ 导航

    private boolean handleUrl(String url) {
        if (url == null) {
            return false;
        }
        if (url.startsWith("blob:") || url.startsWith("data:") || url.startsWith("about:")) {
            return false;
        }
        if (url.startsWith("http://") || url.startsWith("https://")) {
            if (url.contains("/api/report")) {
                downloadReport(url);
                return true;
            }
            if (url.startsWith(base)) {
                return false;
            }
            if (url.startsWith("http://" + host()) || url.startsWith("https://" + host())) {
                return false;
            }
            openExternal(url);
            return true;
        }
        openExternal(url);
        return true;
    }

    private String host() {
        try {
            return new URL(base).getAuthority();
        } catch (Exception e) {
            return "";
        }
    }

    private void load() {
        mainFrameFailed = false;
        baseInput.setText(base);
        web.loadUrl(base + "/");
    }

    private void showError(String why) {
        bar.setVisibility(View.GONE);
        errorText.setText("连不上后端。\n" + why
                + "\n\n手机要和跑后端的那台电脑在同一个 Wi-Fi / 局域网，地址不对可以在下面改。");
        errorBox.setVisibility(View.VISIBLE);
    }

    // ------------------------------------------------------------ 语音（录音 → 文字）

    /** 注入成 window.LYF：页面只调一个 record()，是开始还是结束由这里判断。 */
    public class VoiceBridge {
        @JavascriptInterface
        public boolean available() {
            return true;
        }

        @JavascriptInterface
        public void record() {
            ui.post(new Runnable() {
                @Override
                public void run() {
                    toggleRecord();
                }
            });
        }
    }

    private void toggleRecord() {
        if (recording) {
            recording = false;   // 录音线程自己收尾、上传；这里只翻标记
            return;
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC_JS);
            return;
        }
        startRecord();
    }

    private void startRecord() {
        int min = AudioRecord.getMinBufferSize(VOICE_RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT);
        int bufSize = Math.max(min * 4, 16384);
        try {
            recorder = new AudioRecord(MediaRecorder.AudioSource.MIC, VOICE_RATE,
                    AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, bufSize);
        } catch (Exception e) {
            toast("开不了麦克风：" + e.getMessage());
            return;
        }
        if (recorder.getState() != AudioRecord.STATE_INITIALIZED) {
            recorder.release();
            recorder = null;
            toast("麦克风被别的应用占着，过一会儿再试");
            return;
        }
        recording = true;
        recStarted = System.currentTimeMillis();
        new Thread(new Runnable() {
            @Override
            public void run() {
                ByteArrayOutputStream pcm = new ByteArrayOutputStream();
                short[] buf = new short[4096];
                try {
                    recorder.startRecording();
                    while (recording) {
                        int n = recorder.read(buf, 0, buf.length);
                        if (n <= 0) {
                            break;
                        }
                        byte[] bytes = new byte[n * 2];
                        for (int i = 0; i < n; i++) {
                            bytes[2 * i] = (byte) (buf[i] & 0xff);
                            bytes[2 * i + 1] = (byte) ((buf[i] >> 8) & 0xff);
                        }
                        pcm.write(bytes, 0, bytes.length);
                        if (System.currentTimeMillis() - recStarted > VOICE_MAX_MS) {
                            break;
                        }
                    }
                } catch (Exception e) {
                    // 读失败也别丢了已经录到的部分
                    recError = e.getMessage() == null ? e.toString() : e.getMessage();
                } finally {
                    recording = false;
                    try {
                        recorder.stop();
                    } catch (Exception ignored) {
                        // 没 start 过会抛，忽略
                    }
                    try {
                        recorder.release();
                    } catch (Exception ignored) {
                        // 同上
                    }
                    recorder = null;
                }
                if (recError != null) {
                    callVoice(null, "录音出错：" + recError);
                    recError = null;
                    return;
                }
                byte[] raw = pcm.toByteArray();
                if (raw.length < VOICE_RATE / 2) {   // 不到 0.5 秒
                    callVoice(null, "太短了，按住多说两个字再停");
                    return;
                }
                callVoiceBusy(true);
                try {
                    callVoice(sttOnce(toWav(raw, VOICE_RATE)), null);
                } catch (Exception e) {
                    callVoice(null, e.getMessage() == null ? e.toString() : e.getMessage());
                }
            }
        }, "voice-rec").start();
    }

    private volatile String recError = null;

    /** 把整段语音交给后端 /api/stt，返回识别出的文字。 */
    private String sttOnce(byte[] wav) throws Exception {
        String url = base + "/api/stt";
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setRequestMethod("POST");
        c.setConnectTimeout(15000);
        c.setReadTimeout(120000);
        c.setDoOutput(true);
        c.setFixedLengthStreamingMode(wav.length);
        c.setRequestProperty("Content-Type", "audio/wav");
        String cookie = CookieManager.getInstance().getCookie(url);
        if (cookie != null && !cookie.isEmpty()) {
            c.setRequestProperty("Cookie", cookie);
        }
        OutputStream out = c.getOutputStream();
        try {
            out.write(wav);
        } finally {
            out.close();
        }
        int code = c.getResponseCode();
        String body = readText(code >= 400 ? c.getErrorStream() : c.getInputStream());
        if (code == 401) {
            throw new Exception("登录过期了，回 App 重新登录");
        }
        JSONObject obj;
        try {
            obj = new JSONObject(body);
        } catch (Exception e) {
            throw new Exception("服务器返回的不是 JSON（HTTP " + code + "）："
                    + body.substring(0, Math.min(120, body.length())));
        }
        if (code == 200) {
            return obj.optString("text", "");
        }
        throw new Exception(obj.optString("message", "HTTP " + code));
    }

    private static String readText(InputStream in) throws Exception {
        if (in == null) {
            return "";
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        try {
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
        } finally {
            in.close();
        }
        return new String(out.toByteArray(), "UTF-8");
    }

    /** 16 bit 单声道 PCM → WAV 字节（44 字节头，全小端）。 */
    private static byte[] toWav(byte[] pcm, int rate) {
        ByteArrayOutputStream o = new ByteArrayOutputStream(44 + pcm.length);
        o.write('R'); o.write('I'); o.write('F'); o.write('F');
        le32(o, 36 + pcm.length);
        o.write('W'); o.write('A'); o.write('V'); o.write('E');
        o.write('f'); o.write('m'); o.write('t'); o.write(' ');
        le32(o, 16);
        le16(o, 1);              // PCM
        le16(o, 1);              // 单声道
        le32(o, rate);
        le32(o, rate * 2);       // 每秒字节数
        le16(o, 2);              // 块对齐
        le16(o, 16);             // 位深
        o.write('d'); o.write('a'); o.write('t'); o.write('a');
        le32(o, pcm.length);
        o.write(pcm, 0, pcm.length);
        return o.toByteArray();
    }

    private static void le32(ByteArrayOutputStream o, int v) {
        o.write(v & 0xff);
        o.write((v >> 8) & 0xff);
        o.write((v >> 16) & 0xff);
        o.write((v >> 24) & 0xff);
    }

    private static void le16(ByteArrayOutputStream o, int v) {
        o.write(v & 0xff);
        o.write((v >> 8) & 0xff);
    }

    private void callVoice(final String text, final String err) {
        final String js = "window.__lyfVoice&&window.__lyfVoice("
                + (text == null ? "null" : JSONObject.quote(text)) + ","
                + (err == null ? "null" : JSONObject.quote(err)) + ")";
        ui.post(new Runnable() {
            @Override
            public void run() {
                if (web != null) {
                    web.evaluateJavascript(js, null);
                }
            }
        });
    }

    private void callVoiceBusy(boolean on) {
        final String js = "window.__lyfVoiceBusy&&window.__lyfVoiceBusy(" + (on ? "true" : "false") + ")";
        ui.post(new Runnable() {
            @Override
            public void run() {
                if (web != null) {
                    web.evaluateJavascript(js, null);
                }
            }
        });
    }

    // ------------------------------------------------------------ 报告下载

    private void downloadReport(String url) {
        final String name = reportName(url);
        toast("正在下载报告…");
        new Thread(new Runnable() {
            @Override
            public void run() {
                File got = null;
                String err = null;
                try {
                    got = fetch(url, name);
                } catch (Exception e) {
                    err = e.getMessage() == null ? e.toString() : e.getMessage();
                }
                final File f = got;
                final String why = err;
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        if (f == null) {
                            toast("下载失败：" + why);
                            return;
                        }
                        openPdf(f);
                    }
                });
            }
        }, "report-download").start();
    }

    private File fetch(String url, String name) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(60000);
        c.setInstanceFollowRedirects(true);
        String cookie = CookieManager.getInstance().getCookie(url);
        if (cookie != null && !cookie.isEmpty()) {
            c.setRequestProperty("Cookie", cookie);
        }
        int code = c.getResponseCode();
        if (code == 401) {
            throw new Exception("登录过期，请回 App 重新登录");
        }
        if (code != 200) {
            throw new Exception("服务器返回 HTTP " + code);
        }
        File dir = ReportProvider.dir(this);
        if (!dir.isDirectory() && !dir.mkdirs()) {
            throw new Exception("建目录失败");
        }
        File f = new File(dir, name);
        InputStream in = c.getInputStream();
        FileOutputStream os = new FileOutputStream(f);
        byte[] buf = new byte[8192];
        long total = 0;
        int n;
        try {
            while ((n = in.read(buf)) > 0) {
                os.write(buf, 0, n);
                total += n;
            }
        } finally {
            try { os.close(); } catch (Exception ignored) { }
            try { in.close(); } catch (Exception ignored) { }
            c.disconnect();
        }
        if (total < 1024) {
            f.delete();
            throw new Exception("只拿到 " + total + " 字节，可能不是报告");
        }
        return f;
    }

    private void openPdf(File f) {
        Uri uri = Uri.parse("content://" + ReportProvider.AUTHORITY + "/" + Uri.encode(f.getName()));
        Intent i = new Intent(Intent.ACTION_VIEW);
        i.setDataAndType(uri, "application/pdf");
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            startActivity(i);
            toast("已保存 " + f.getName());
        } catch (ActivityNotFoundException e) {
            toast("手机没装 PDF 阅读器，文件在 " + f.getAbsolutePath());
        }
    }

    private String reportName(String url) {
        String name = null;
        try {
            int q = url.indexOf('?');
            if (q >= 0) {
                for (String part : url.substring(q + 1).split("&")) {
                    int eq = part.indexOf('=');
                    if (eq > 0 && "name".equals(part.substring(0, eq))) {
                        name = URLDecoder.decode(part.substring(eq + 1), "UTF-8");
                    }
                }
            }
        } catch (Exception ignored) { }
        if (name == null || name.trim().isEmpty()) {
            name = "report.pdf";
        }
        name = name.replaceAll("[\\\\/:*?\"<>|]", "_").trim();
        if (!name.toLowerCase().endsWith(".pdf")) {
            name = name + ".pdf";
        }
        return name;
    }

    // ------------------------------------------------------------ 外部打开

    private void openExternal(String url) {
        if (url == null) {
            return;
        }
        try {
            Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
        } catch (Exception e) {
            toast("打不开这个链接");
        }
    }

    // ------------------------------------------------------------ 设置

    private void showMenu() {
        new AlertDialog.Builder(this)
                .setTitle("App 设置")
                .setItems(new String[]{"重新加载", "换服务器地址", "清除缓存", "关于"}, (d, which) -> {
                    if (which == 0) {
                        load();
                    } else if (which == 1) {
                        askBase();
                    } else if (which == 2) {
                        web.clearCache(true);
                        CookieManager.getInstance().removeAllCookies(null);
                        toast("缓存已清");
                    } else {
                        toast("聊愈有方 1.0 · 内网直连，仅供课题使用");
                    }
                })
                .show();
    }

    private void askBase() {
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        input.setText(base);
        input.setSelection(input.getText().length());
        new AlertDialog.Builder(this)
                .setTitle("后端地址")
                .setMessage("例：http://100.81.23.253:9740")
                .setView(input)
                .setPositiveButton("保存并重试", (d, w) -> {
                    String v = normalise(input.getText().toString().trim());
                    if (v.isEmpty()) {
                        toast("地址不能为空");
                        return;
                    }
                    base = v;
                    prefs().edit().putString(KEY_BASE, base).apply();
                    load();
                })
                .setNegativeButton("取消", null)
                .show();
    }

    // ------------------------------------------------------------ 杂项

    private LinearLayout buildErrorBox() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setBackgroundColor(Color.WHITE);
        box.setGravity(Gravity.CENTER);
        int pad = dp(24);
        box.setPadding(pad, pad, pad, pad);
        box.setVisibility(View.GONE);

        TextView title = new TextView(this);
        title.setText("没连上");
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        title.setTextColor(Color.parseColor("#1b1b1b"));
        box.addView(title);

        errorText = new TextView(this);
        errorText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        errorText.setTextColor(Color.parseColor("#555555"));
        errorText.setPadding(0, dp(12), 0, dp(12));
        box.addView(errorText);

        baseInput = new EditText(this);
        baseInput.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        baseInput.setSingleLine(true);
        baseInput.setText(base);
        box.addView(baseInput);

        Button retry = new Button(this);
        retry.setText("保存并重试");
        retry.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String v2 = normalise(baseInput.getText().toString().trim());
                if (v2.isEmpty()) {
                    toast("地址不能为空");
                    return;
                }
                base = v2;
                prefs().edit().putString(KEY_BASE, base).apply();
                load();
            }
        });
        box.addView(retry);
        return box;
    }

    private SharedPreferences prefs() {
        return getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    private static String normalise(String url) {
        if (url == null) {
            return "";
        }
        String v = url.trim();
        if (v.isEmpty()) {
            return "";
        }
        if (!v.startsWith("http://") && !v.startsWith("https://")) {
            v = "http://" + v;
        }
        while (v.endsWith("/")) {
            v = v.substring(0, v.length() - 1);
        }
        return v;
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    private void toast(String msg) {
        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show();
    }
}