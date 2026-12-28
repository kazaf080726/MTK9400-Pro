// MTKPreloader Tools · v15 Liquid Glass —— WebView2 宿主
//
// 界面就是 ui/web/index.html（v15 液态玻璃的 1:1 HTML/CSS/JS），由 Windows 自带的
// Microsoft Edge WebView2（Chromium）渲染；不再用 Qt Widgets 自绘，所以光斑、透镜、
// backdrop-filter、粒子、倾斜、扯衣服、弹窗液态展开……全部与浏览器里一模一样。
//
// 本文件只做四件事：
//   1. 用 Qt 开一个窗口，把 WebView2 控件铺满（Qt 本来就在依赖里，不新增 UI 框架）。
//   2. 起 Python 的 backend/web_server.py（静态 UI + JSON-RPC + SSE 日志）。
//   3. 通过 window.chrome.webview.postMessage 给页面提供原生文件/目录选择、复制、
//      打开目录这些浏览器做不了的事（最少的「新依赖」：WebView2Loader.dll ≈ 190 KB，
//      运行时用 Windows 自带的 Edge WebView2 Runtime）。
//   4. 关窗时优雅收掉后端会话（关 stdin → Python 侧 close session）。
//
// 作者：Kazaf-DeepSeek harness
#include <QApplication>
#include <QMainWindow>
#include <QWidget>
#include <QProcess>
#include <QProcessEnvironment>
#include <QFileDialog>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QJsonParseError>
#include <QDir>
#include <QFileInfo>
#include <QFile>
#include <QStandardPaths>
#include <QDesktopServices>
#include <QClipboard>
#include <QPushButton>
#include <QAbstractButton>
#include <QMessageBox>
#include <QTimer>
#include <QIcon>
#include <QEvent>
#include <QResizeEvent>
#include <QUrl>
#include <QDebug>
#include <QElapsedTimer>
#include <QStackedWidget>
#include <QRegularExpression>
#include <QPainter>
#include <QPainterPath>
#include <QLinearGradient>
#include <QRadialGradient>
#include <QPixmap>

#include <windows.h>
#include <objbase.h>
#include <WebView2.h>

#include <functional>

// ------------------------------------------------------------------ 启动耗时埋点
// 只有设置环境变量 MTKDL_BOOT_TIMING=<文件路径> 才写；用于对比启动优化前后的各阶段耗时。
static QElapsedTimer g_bootTimer;
static QString g_bootLog;
static void bootMark(const QString &what)
{
    if (g_bootLog.isEmpty()) return;
    QFile f(g_bootLog);
    if (f.open(QIODevice::WriteOnly | QIODevice::Append))
        f.write(QString("%1\t%2\n").arg(g_bootTimer.elapsed()).arg(what).toUtf8());
}

// ------------------------------------------------------------------ 原生启动画面
// 启动画面用构建期预渲染好的 splash.png（带品牌字样的整图）：Qt 只做一次位图拷贝，
// 不触发字体初始化 / 文字排版（实测 Qt 首帧中文排版要 ~0.4s，会拖慢启动）。
class SplashWidget : public QWidget {
public:
    explicit SplashWidget(const QString &root, QWidget *parent = nullptr) : QWidget(parent) {
        src_ = QPixmap(root + "/ui/web/assets/splash.png");
        setAttribute(Qt::WA_OpaquePaintEvent);
        if (!src_.isNull()) cache_ = src_.scaled(1382, 912, Qt::KeepAspectRatioByExpanding, Qt::SmoothTransformation);
        timer_ = new QTimer(this);
        connect(timer_, &QTimer::timeout, this, [this] {
            phase_ += 0.016;
            if (phase_ > 1.0) phase_ = 0.0;
            update(barRect().adjusted(-2, -2, 2, 2).toAlignedRect());
        });
        timer_->start(33);
    }
    void stopAnim() { if (timer_) timer_->stop(); }
protected:
    void resizeEvent(QResizeEvent *e) override {
        QWidget::resizeEvent(e);
        if (!src_.isNull()) cache_ = src_.scaled(size(), Qt::KeepAspectRatioByExpanding, Qt::SmoothTransformation);
    }
    void paintEvent(QPaintEvent *) override {
        bootMark("splash-paint-start");
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, true);
        if (!cache_.isNull()) {
            p.drawPixmap((width() - cache_.width()) / 2, (height() - cache_.height()) / 2, cache_);
        } else {
            p.fillRect(rect(), QColor(7, 15, 32));
        }
        // 加载动画：只重绘进度条区域（底图已缓存，代价极小）
        if (!src_.isNull()) {
            const QRectF bar = barRect();
            const qreal segW = bar.width() * 0.42;
            const qreal x = bar.left() + phase_ * (bar.width() - segW);
            p.save();
            QPainterPath clip;
            clip.addRoundedRect(bar, bar.height() / 2.0, bar.height() / 2.0);
            p.setClipPath(clip);
            QLinearGradient fg(bar.left(), 0, bar.right(), 0);
            fg.setColorAt(0.0, QColor(124, 196, 255));
            fg.setColorAt(1.0, QColor(94, 234, 212));
            p.fillRect(QRectF(x, bar.top(), segW, bar.height()), fg);
            p.restore();
        }
        bootMark("splash-paint-end");
    }
private:
    QRectF barRect() const {
        // splash.png（1382×912）里进度条轨道的内框位置；按 cover 缩放映射到窗口坐标
        const double w = width(), h = height();
        const double s = qMax(w / 1382.0, h / 912.0);
        const double ox = (w - 1382.0 * s) / 2.0, oy = (h - 912.0 * s) / 2.0;
        return QRectF(ox + 561.0 * s, oy + 601.5 * s, 260.0 * s, 6.0 * s);
    }
    QPixmap src_, cache_;
    QTimer *timer_ = nullptr;
    qreal phase_ = 0.0;
};

// ------------------------------------------------------------------ COM 小工具
template <class I>
class ComObject : public I {
    LONG refs_ = 1;
    IID iid_;
public:
    explicit ComObject(const IID &iid) : iid_(iid) {}
    virtual ~ComObject() = default;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void **ppv) override {
        if (!ppv) return E_POINTER;
        if (IsEqualIID(riid, IID_IUnknown) || IsEqualIID(riid, iid_)) {
            *ppv = static_cast<I *>(this);
            AddRef();
            return S_OK;
        }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return (ULONG)InterlockedIncrement(&refs_); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = (ULONG)InterlockedDecrement(&refs_);
        if (!r) delete this;
        return r;
    }
};

using CreateEnvFn = HRESULT (STDAPICALLTYPE *)(PCWSTR, PCWSTR, ICoreWebView2EnvironmentOptions *,
                                              ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *);

// 应用内更新路径校验：后端 Python 的 %TEMP% 常是 8.3 短路径（C:\Users\ADMINI~1\...），
// 而 QDir::tempPath() 返回长路径（C:\Users\Administrator\...）；QFileInfo::canonicalFilePath()
// 对短路径不一定展开，直接 startsWith 会误拒绝合法更新包。先用 Win32 长路径归一化。
static QString longNativePath(const QString &p) {
    if (p.isEmpty()) return QString();
    const std::wstring w = p.toStdWString();
    wchar_t buf[32768];
    DWORD n = GetLongPathNameW(w.c_str(), buf, 32768);
    QString r = (n > 0 && n < 32768) ? QString::fromWCharArray(buf, n) : p;
    return QDir::fromNativeSeparators(QDir::cleanPath(r));
}

// ------------------------------------------------------------------ 主窗口
class WebWindow : public QMainWindow {
public:
    WebWindow(const QString &root, const QString &python, const QString &server)
        : root_(root), python_(python), server_(server) {
        setWindowTitle(QStringLiteral("MTKPreloader Tools · Liquid Glass"));
        const QString appDir = QCoreApplication::applicationDirPath();
        QIcon ic(appDir + "/app.ico");
        if (!ic.isNull()) setWindowIcon(ic);
        resize(1382, 912);
        setMinimumSize(1000, 700);
        stack_ = new QStackedWidget(this);
        setCentralWidget(stack_);
        splash_ = new SplashWidget(root_, stack_);
        stack_->addWidget(splash_);
        container_ = new QWidget(stack_);
        container_->setAttribute(Qt::WA_NativeWindow);
        container_->setAttribute(Qt::WA_OpaquePaintEvent);
        container_->setStyleSheet("background:#04070f;");
        container_->installEventFilter(this);
        stack_->addWidget(container_);
        stack_->setCurrentWidget(splash_);
        setStyleSheet("QMainWindow{background:#04070f;}");

        auto autoClose = qgetenv("MTKDL_AUTOCLOSE_MS");
        if (!autoClose.isEmpty()) {
            QTimer::singleShot(autoClose.toInt(), this, [this] { close(); });
        }
        shotPath_ = QString::fromLocal8Bit(qgetenv("MTKDL_WEBVIEW_SHOT"));
    }

    void boot() {
        bootMark("python-start");
        proc_ = new QProcess(this);
        proc_->setWorkingDirectory(root_);
        QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
        env.insert("PYTHONUTF8", "1");
        env.insert("PYTHONIOENCODING", "utf-8");
        proc_->setProcessEnvironment(env);
        proc_->setProcessChannelMode(QProcess::SeparateChannels);
        connect(proc_, &QProcess::readyReadStandardOutput, this, [this] { onProcOut(); });
        connect(proc_, &QProcess::readyReadStandardError, this, [this] { errBuf_ += proc_->readAllStandardError(); });
        connect(proc_, &QProcess::errorOccurred, this, [this](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart && !closing_) backendFailed("Python 启动失败：" + proc_->errorString() + "\n" + python_);
        });
        connect(proc_, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), this,
                [this](int code, QProcess::ExitStatus) {
                    if (!closing_ && !webview_)
                        backendFailed(QString("Web 界面服务提前退出（rc=%1）\n%2").arg(code).arg(QString::fromUtf8(errBuf_.right(600))));
                });
        proc_->start(python_, {server_, "--port", "0", "--watch-stdin"});
        // 并行：Python 后端启动的同时，WebView2 环境/控制器也开始创建；
        // 两者都就绪后马上导航，不再串行等待 PORT → 再建 WebView2。
        initWebView();
    }

protected:
    void resizeEvent(QResizeEvent *e) override {
        QMainWindow::resizeEvent(e);
        syncBounds();
    }
    bool eventFilter(QObject *o, QEvent *e) override {
        if (o == container_ && (e->type() == QEvent::Resize || e->type() == QEvent::Show ||
                                e->type() == QEvent::DevicePixelRatioChange || e->type() == QEvent::ScreenChangeInternal))
            syncBounds();
        return QMainWindow::eventFilter(o, e);
    }
    void closeEvent(QCloseEvent *e) override {
        closing_ = true;
        if (proc_) {
            try { proc_->closeWriteChannel(); } catch (...) {}
            if (!proc_->waitForFinished(1200)) {
                proc_->terminate();
                if (!proc_->waitForFinished(900)) proc_->kill();
            }
        }
        if (controller_) {
            try { controller_->Close(); } catch (...) {}
        }
        QMainWindow::closeEvent(e);
    }

private:
    // ---------------- backend process ----------------
    void onProcOut() {
        outBuf_ += proc_->readAllStandardOutput();
        int i;
        while ((i = outBuf_.indexOf('\n')) >= 0) {
            QByteArray line = outBuf_.left(i).trimmed();
            outBuf_.remove(0, i + 1);
            if (line.startsWith("PORT=")) {
                bool ok = false;
                int port = line.mid(5).toInt(&ok);
                if (ok && port > 0) {
                    if (port_ < 0) {
                        port_ = port;
                        url_ = QString("http://127.0.0.1:%1/").arg(port);
                        bootMark("port-received " + url_);
                        maybeNavigate();
                    }
                }
            }
        }
    }

    void backendFailed(const QString &msg) {
        if (shownError_) return;
        shownError_ = true;
        QMessageBox::critical(this, "MTKPreloader Tools", msg + "\n\n请确认安装完整（backend/web_server.py、mtkdl.ini 的 python 路径）。");
        QTimer::singleShot(0, qApp, &QApplication::quit);
    }

    // ---------------- WebView2 ----------------
    void initWebView() {
        if (webviewInitStarted_) return;
        webviewInitStarted_ = true;
        bootMark("webview-env-start");
        QString dataDir = QString::fromLocal8Bit(qgetenv("MTKDL_WEBVIEW_DATA"));
        if (dataDir.isEmpty())
            dataDir = QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation) + "/WebView2";
        QDir().mkpath(dataDir);

        HMODULE h = nullptr;
        const QString appDir = QCoreApplication::applicationDirPath();
        h = LoadLibraryW((appDir + "/WebView2Loader.dll").toStdWString().c_str());
        if (!h) h = LoadLibraryW(L"WebView2Loader.dll");
        if (!h) {
            webViewUnavailable(E_FAIL, "找不到 WebView2Loader.dll（安装目录不完整）");
            return;
        }
        createEnv_ = (CreateEnvFn)(void *)GetProcAddress(h, "CreateCoreWebView2EnvironmentWithOptions");
        if (!createEnv_) {
            webViewUnavailable(E_FAIL, "WebView2Loader.dll 版本不匹配（缺 CreateCoreWebView2EnvironmentWithOptions）");
            return;
        }

        auto *handler = new (std::nothrow) EnvHandler(
            this, [this](HRESULT hr, ICoreWebView2Environment *env) {
                if (FAILED(hr) || !env) {
                    wchar_t buf[256] = {0};
                    swprintf(buf, 256, L"0x%08X", (unsigned)hr);
                    webViewUnavailable(hr, QString("CreateCoreWebView2Environment 失败（%1）").arg(QString::fromWCharArray(buf)));
                    return;
                }
                env_ = env;
                env_->AddRef();
                bootMark("webview-env-ready");
                QString msg = QString::fromLocal8Bit(qgetenv("MTKDL_WEBVIEW_DEBUG"));
                if (!msg.isEmpty()) qDebug() << "[webview] environment ready";
                HRESULT hr2 = env_->CreateCoreWebView2Controller((HWND)container_->winId(), new ControllerHandler(this));
                if (FAILED(hr2)) webViewUnavailable(hr2, "CreateCoreWebView2Controller 失败");
            });
        HRESULT hr = createEnv_(nullptr, dataDir.toStdWString().c_str(), nullptr, handler);
        if (FAILED(hr)) {
            handler->Release();
            webViewUnavailable(hr, "CreateCoreWebView2EnvironmentWithOptions 调用失败");
        }
    }

    void onControllerReady(HRESULT hr, ICoreWebView2Controller *controller) {
        bootMark("webview-controller-ready");
        if (FAILED(hr) || !controller) {
            webViewUnavailable(hr, "WebView2 控制器创建失败");
            return;
        }
        controller_ = controller;
        controller_->AddRef();
        HRESULT r = controller_->get_CoreWebView2(&webview_);
        if (FAILED(r) || !webview_) { webViewUnavailable(r, "拿不到 ICoreWebView2"); return; }
        ICoreWebView2Controller2 *c2 = nullptr;
        if (SUCCEEDED(controller_->QueryInterface(IID_ICoreWebView2Controller2, (void **)&c2)) && c2) {
            COREWEBVIEW2_COLOR bg = {255, 4, 7, 15};   // #04070f，避免页面加载前白闪
            c2->put_DefaultBackgroundColor(bg);
            c2->Release();
        }

        ICoreWebView2Settings *st = nullptr;
        if (SUCCEEDED(webview_->get_Settings(&st)) && st) {
            st->put_IsStatusBarEnabled(FALSE);
            st->put_IsZoomControlEnabled(FALSE);
            st->put_IsBuiltInErrorPageEnabled(TRUE);
            st->put_AreDefaultContextMenusEnabled(TRUE);   // 输入框右键粘贴 / 日志复制
            const bool dev = !qgetenv("MTKDL_DEVTOOLS").isEmpty();
            st->put_AreDevToolsEnabled(dev ? TRUE : FALSE);
            st->Release();
        }
        controller_->put_IsVisible(TRUE);

        EventRegistrationToken tok{};
        auto *wm = new WebMsgHandler(this, [this](const QString &json) { onWebMessage(json); });
        webview_->add_WebMessageReceived(wm, &tok);
        wm->Release();

        auto *nav = new NavHandler(this, [this](HRESULT h, ICoreWebView2NavigationCompletedEventArgs *args) {
            BOOL ok = FALSE;
            if (args) args->get_IsSuccess(&ok);
            bootMark(QString("nav-completed ok=%1").arg(ok ? 1 : 0));
            if (ok && webview_) {
                auto *sh = new ScriptHandler(this, [](HRESULT, const QString &res) { bootMark("js " + res); });
                webview_->ExecuteScript(
                    L"JSON.stringify((function(){var p=performance.timing||{};var n=performance.getEntriesByType('navigation')[0]||{};"
                    L"var f=performance.getEntriesByName('first-contentful-paint')[0];return {dcl:p.domContentLoadedEventEnd?Math.round(p.domContentLoadedEventEnd-p.navigationStart):null,"
                    L"load:p.loadEventEnd?Math.round(p.loadEventEnd-p.navigationStart):null,fcp:f?Math.round(f.startTime):null,"
                    L"res:n.responseStart?Math.round(n.responseStart):null,now:Math.round(performance.now()),ready:window.__appReady===true};})())",
                    sh);
                if (splash_) splash_->stopAnim();
                if (stack_ && container_) stack_->setCurrentWidget(container_);
                if (controller_) controller_->put_IsVisible(TRUE);
                QTimer::singleShot(0, this, [this] { syncBounds(); });
                bootMark("page-shown");
            }
            if (!ok) {
                if (!navFailed_) {
                    navFailed_ = true;
                    QMessageBox::warning(this, "MTKPreloader Tools",
                        "本地界面加载失败。\n\n请确认 127.0.0.1 未被防火墙 / 安全软件拦截，然后重新打开。");
                }
            } else {
                const QString sp = shotPath_;
                if (!sp.isEmpty()) QTimer::singleShot(1800, this, [this, sp] { captureTo(sp); });
                const QString ht = QString::fromLocal8Bit(qgetenv("MTKDL_HOSTTEST_OUT"));
                if (!ht.isEmpty()) QTimer::singleShot(1500, this, [this, ht] { runHostTest(ht); });
            }
        });
        webview_->add_NavigationCompleted(nav, &tok);
        nav->Release();

        auto *nw = new NewWindowHandler(this, [](ICoreWebView2NewWindowRequestedEventArgs *a) {
            if (a) a->put_Handled(TRUE);
        });
        webview_->add_NewWindowRequested(nw, &tok);
        nw->Release();

        syncBounds();
        ctlReady_ = true;
        maybeNavigate();
    }

    void maybeNavigate() {
        if (navigated_ || !ctlReady_ || !webview_ || url_.isEmpty()) return;
        navigated_ = true;
        syncBounds();
        bootMark("navigate");
        webview_->Navigate(url_.toStdWString().c_str());
        QTimer::singleShot(0, this, [this] { syncBounds(); });
    }

    void syncBounds() {
        if (!controller_ || !container_) return;
        const qreal dpr = container_->devicePixelRatioF();
        const QRect rc = container_->rect();
        RECT r{0, 0, (LONG)qRound(rc.width() * dpr), (LONG)qRound(rc.height() * dpr)};
        controller_->put_Bounds(r);
    }

    void webViewUnavailable(HRESULT hr, const QString &why) {
        if (shownError_) return;
        shownError_ = true;
        const QString appDir = QCoreApplication::applicationDirPath();
        const QString classic = appDir + "/MTKDeepLoaderNext-classic.exe";
        QMessageBox mb(this);
        mb.setIcon(QMessageBox::Warning);
        mb.setWindowTitle("MTKPreloader Tools");
        mb.setText("无法启动液态玻璃界面（WebView2）");
        mb.setInformativeText(QString("%1\n错误码：0x%2\n\n"
            "本界面用 Windows 自带的 Microsoft Edge WebView2 运行时（Chromium）。\n"
            "如果系统缺少它，装一次 Microsoft Edge WebView2 Runtime（Evergreen）即可；\n"
            "Win11 与绝大多数 Win10 已经内置。\n\n"
            "可以先用经典界面（Qt Widgets）继续操作。")
            .arg(why).arg((quint32)hr, 8, 16, QChar('0')));
        QAbstractButton *btnClassic = nullptr;
        if (QFile::exists(classic)) btnClassic = mb.addButton("用经典界面打开", QMessageBox::AcceptRole);
        QAbstractButton *btnWeb = mb.addButton("打开 WebView2 下载页", QMessageBox::ActionRole);
        mb.addButton("关闭", QMessageBox::RejectRole);
        mb.exec();
        if (btnClassic && mb.clickedButton() == btnClassic) {
            QProcess::startDetached(classic, {}, appDir);
            QTimer::singleShot(100, qApp, &QApplication::quit);
            return;
        }
        if (mb.clickedButton() == btnWeb)
            QDesktopServices::openUrl(QUrl("https://developer.microsoft.com/microsoft-edge/webview2/"));
        QTimer::singleShot(0, qApp, &QApplication::quit);
    }

    // ---------------- JS ↔ native bridge ----------------
    void onWebMessage(const QString &json) {
        QJsonParseError pe;
        QJsonDocument doc = QJsonDocument::fromJson(json.toUtf8(), &pe);
        if (pe.error != QJsonParseError::NoError || !doc.isObject()) return;
        const QJsonObject o = doc.object();
        const int id = o.value("id").toInt();
        const QString cmd = o.value("cmd").toString();
        if (cmd == "appReady") {
            bootMark("app-ready " + json.trimmed());
            return;
        }
        QJsonObject rep;
        rep["id"] = id;
        QString error;
        QString outPath;
        bool ok = false;

        if (cmd == "pickFile") {
            const QString f = QFileDialog::getOpenFileName(this, o.value("title").toString("选择文件"),
                o.value("start").toString(), o.value("filters").toString("所有文件 (*.*)"));
            if (!f.isEmpty()) { rep["path"] = QDir::toNativeSeparators(f); ok = true; }
        } else if (cmd == "pickFolder") {
            const QString f = QFileDialog::getExistingDirectory(this, o.value("title").toString("选择目录"),
                o.value("start").toString());
            if (!f.isEmpty()) { rep["path"] = QDir::toNativeSeparators(f); ok = true; }
        } else if (cmd == "pickSave") {
            QString start = o.value("start").toString();
            if (start.isEmpty()) start = o.value("defaultName").toString();
            const QString f = QFileDialog::getSaveFileName(this, o.value("title").toString("保存文件"),
                start, o.value("filters").toString("所有文件 (*.*)"));
            if (!f.isEmpty()) { rep["path"] = QDir::toNativeSeparators(f); ok = true; }
        } else if (cmd == "saveText") {
            const QString f = QFileDialog::getSaveFileName(this, o.value("title").toString("保存文件"),
                o.value("defaultName").toString("mtkdl_log.txt"), "文本 (*.txt);;所有文件 (*.*)");
            if (!f.isEmpty()) {
                QFile file(f);
                if (file.open(QIODevice::WriteOnly)) {
                    file.write(o.value("text").toString().toUtf8());
                    file.close();
                    rep["path"] = QDir::toNativeSeparators(f); ok = true;
                } else error = "写文件失败：" + file.errorString();
            }
        } else if (cmd == "readText") {
            const QString p = o.value("path").toString();
            QFile file(p);
            if (!file.exists()) error = "文件不存在：" + p;
            else if (file.size() > 32 * 1024 * 1024) error = "文件太大（>32MB），不适合当文本读";
            else if (!file.open(QIODevice::ReadOnly)) error = "读文件失败：" + file.errorString();
            else {
                rep["text"] = QString::fromUtf8(file.readAll());
                file.close();
                ok = true;
            }
        } else if (cmd == "copy") {
            QGuiApplication::clipboard()->setText(o.value("text").toString());
            ok = true;
        } else if (cmd == "openPath") {
            const QString p = o.value("path").toString();
            const QFileInfo fi(p);
            if (p.isEmpty()) error = "路径为空";
            else if (!fi.exists()) error = "路径不存在：" + p;
            else if (!fi.isDir()) error = "只能打开目录：" + p;   // 不让 JS 借宿主启动任意可执行文件
            else { ok = QDesktopServices::openUrl(QUrl::fromLocalFile(fi.absoluteFilePath())); if (!ok) error = "无法打开：" + p; }
        } else if (cmd == "updateApply") {
            // 应用内更新：只允许执行 %TEMP%/MTKPreloaderTools-update-*/MTKPreloaderTools-Setup-x.y.z.exe
            const QString p = o.value("path").toString();
            const QFileInfo fi(p);
            const QString rawCanon = fi.canonicalFilePath().isEmpty() ? fi.absoluteFilePath() : fi.canonicalFilePath();
            const QString canon = longNativePath(rawCanon);
            QStringList tempRoots;
            tempRoots << longNativePath(QDir::tempPath())
                      << QDir::fromNativeSeparators(QDir::cleanPath(QDir::tempPath()));
            const QString parentName = QFileInfo(canon).dir().dirName();
            static const QRegularExpression updRe("^MTKPreloaderTools-Setup-\\d+(?:\\.\\d+){1,3}\\.exe$",
                                                  QRegularExpression::CaseInsensitiveOption);
            bool underTemp = false;
            for (const QString &tr : tempRoots) {
                if (!tr.isEmpty() && canon.startsWith(tr + "/", Qt::CaseInsensitive)) underTemp = true;
            }
            const bool trusted = !canon.isEmpty() && fi.isFile() && underTemp &&
                                 parentName.startsWith("MTKPreloaderTools-update-", Qt::CaseInsensitive) &&
                                 updRe.match(QFileInfo(canon).fileName()).hasMatch();
            if (!trusted) {
                error = "拒绝执行：更新包不在受信任的临时更新目录，或文件名不合法";
            } else {
                const QString logPath = QDir(QDir::tempPath()).filePath("MTKPreloaderTools-Update.log");
                const QStringList args = QStringList() << "/UPDATE" << ("/log=" + QDir::toNativeSeparators(logPath));
                bootMark("update-apply spawn " + fi.fileName());
                const bool started = QProcess::startDetached(canon, args, QFileInfo(canon).absolutePath());
                if (!started) {
                    error = "无法启动后台更新程序：" + canon;
                } else {
                    ok = true;
                    // 先把响应回给页面，再优雅关闭窗口；后台 Setup 负责结束剩余进程、覆盖文件、校验并重启
                    QTimer::singleShot(650, this, [this] { close(); });
                }
            }
        } else {
            error = "unknown host command: " + cmd;
        }

        rep["ok"] = ok;
        if (!error.isEmpty()) rep["error"] = error;
        const QByteArray payload = QJsonDocument(rep).toJson(QJsonDocument::Compact);
        const QString js = QString::fromUtf8(payload);
        if (webview_) webview_->PostWebMessageAsJson(js.toStdWString().c_str());
    }

    // ---------------- host bridge self-test（自动化验证用） ----------------
    void runHostTest(const QString &out) {
        if (!webview_) return;
        QString tf = QString::fromLocal8Bit(qgetenv("MTKDL_HOSTTEST_FILE"));
        tf.replace("\\", "\\\\").replace("'", "\\'");
        const QString js = QString(
            "(async()=>{try{const h=window.__mtkdl.Host; const a=await h.copy('MTKDL-HOSTTEST');"
            " const b=await h.readText('%1');"
            " window.__htDone = JSON.stringify({copy:!!(a&&a.ok), text:(b===null?-1:b.length), head:(b||'').slice(0,28)});"
            "}catch(e){window.__htDone = JSON.stringify({error:String(e)});}})(); 'started'").arg(tf);
        auto *h0 = new ScriptHandler(this, [](HRESULT, const QString &) {});
        webview_->ExecuteScript(js.toStdWString().c_str(), h0);
        h0->Release();
        QTimer::singleShot(2500, this, [this, out] {
            auto *h = new ScriptHandler(this, [this, out](HRESULT hr, const QString &res) {
                QJsonObject o;
                o["hr"] = QString("0x%1").arg((quint32)hr, 8, 16, QChar('0'));
                o["result"] = res;
                o["clipboard"] = QGuiApplication::clipboard()->text();
                QFile f(out);
                if (f.open(QIODevice::WriteOnly)) f.write(QJsonDocument(o).toJson(QJsonDocument::Compact));
                QTimer::singleShot(300, qApp, &QApplication::quit);
            });
            webview_->ExecuteScript(L"window.__htDone || ''", h);
            h->Release();
        });
    }

    // ---------------- screenshot (自动化验证用) ----------------
    void captureTo(const QString &path) {
        if (!webview_) return;
        IStream *st = nullptr;
        if (FAILED(CreateStreamOnHGlobal(nullptr, TRUE, &st)) || !st) return;
        auto *h = new CaptureHandler(this, [this, st, path](HRESULT hr) {
            if (SUCCEEDED(hr)) {
                HGLOBAL g = nullptr;
                if (SUCCEEDED(GetHGlobalFromStream(st, &g)) && g) {
                    const SIZE_T n = GlobalSize(g);
                    void *p = GlobalLock(g);
                    if (p && n > 0) {
                        QFile f(path);
                        if (f.open(QIODevice::WriteOnly)) f.write((const char *)p, (qint64)n);
                    }
                    if (p) GlobalUnlock(g);
                }
            }
            st->Release();
            QTimer::singleShot(250, qApp, &QApplication::quit);
        });
        webview_->CapturePreview(COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG, st, h);
        h->Release();
    }

    // ---------------- handlers ----------------
    class EnvHandler : public ComObject<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler> {
        WebWindow *w_;
        std::function<void(HRESULT, ICoreWebView2Environment *)> fn_;
    public:
        EnvHandler(WebWindow *w, std::function<void(HRESULT, ICoreWebView2Environment *)> fn)
            : ComObject(IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Environment *env) override {
            if (fn_) fn_(hr, env);
            return S_OK;
        }
    };
    class ControllerHandler : public ComObject<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler> {
        WebWindow *w_;
    public:
        explicit ControllerHandler(WebWindow *w)
            : ComObject(IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler), w_(w) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Controller *c) override {
            w_->onControllerReady(hr, c);
            return S_OK;
        }
    };
    class WebMsgHandler : public ComObject<ICoreWebView2WebMessageReceivedEventHandler> {
        WebWindow *w_;
        std::function<void(const QString &)> fn_;
    public:
        WebMsgHandler(WebWindow *w, std::function<void(const QString &)> fn)
            : ComObject(IID_ICoreWebView2WebMessageReceivedEventHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2 *, ICoreWebView2WebMessageReceivedEventArgs *args) override {
            LPWSTR js = nullptr;
            if (args && SUCCEEDED(args->get_WebMessageAsJson(&js)) && js) {
                fn_(QString::fromWCharArray(js));
                CoTaskMemFree(js);
            }
            return S_OK;
        }
    };
    class NavHandler : public ComObject<ICoreWebView2NavigationCompletedEventHandler> {
        WebWindow *w_;
        std::function<void(HRESULT, ICoreWebView2NavigationCompletedEventArgs *)> fn_;
    public:
        NavHandler(WebWindow *w, std::function<void(HRESULT, ICoreWebView2NavigationCompletedEventArgs *)> fn)
            : ComObject(IID_ICoreWebView2NavigationCompletedEventHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2 *,
                                         ICoreWebView2NavigationCompletedEventArgs *args) override {
            fn_(S_OK, args);
            return S_OK;
        }
    };
    class NewWindowHandler : public ComObject<ICoreWebView2NewWindowRequestedEventHandler> {
        std::function<void(ICoreWebView2NewWindowRequestedEventArgs *)> fn_;
    public:
        explicit NewWindowHandler(WebWindow *, std::function<void(ICoreWebView2NewWindowRequestedEventArgs *)> fn)
            : ComObject(IID_ICoreWebView2NewWindowRequestedEventHandler), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2 *, ICoreWebView2NewWindowRequestedEventArgs *args) override {
            if (fn_) fn_(args);
            return S_OK;
        }
    };
    class ScriptHandler : public ComObject<ICoreWebView2ExecuteScriptCompletedHandler> {
        WebWindow *w_;
        std::function<void(HRESULT, const QString &)> fn_;
    public:
        ScriptHandler(WebWindow *w, std::function<void(HRESULT, const QString &)> fn)
            : ComObject(IID_ICoreWebView2ExecuteScriptCompletedHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, LPCWSTR json) override {
            if (fn_) fn_(hr, json ? QString::fromWCharArray(json) : QString());
            return S_OK;
        }
    };
    class CaptureHandler : public ComObject<ICoreWebView2CapturePreviewCompletedHandler> {
        WebWindow *w_;
        std::function<void(HRESULT)> fn_;
    public:
        CaptureHandler(WebWindow *w, std::function<void(HRESULT)> fn)
            : ComObject(IID_ICoreWebView2CapturePreviewCompletedHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr) override {
            if (fn_) fn_(hr);
            return S_OK;
        }
    };

    QString root_, python_, server_;
    QWidget *container_ = nullptr;
    QStackedWidget *stack_ = nullptr;
    SplashWidget *splash_ = nullptr;
    QProcess *proc_ = nullptr;
    QByteArray outBuf_, errBuf_;
    int port_ = -1;
    QString url_;
    CreateEnvFn createEnv_ = nullptr;
    ICoreWebView2Environment *env_ = nullptr;
    ICoreWebView2Controller *controller_ = nullptr;
    ICoreWebView2 *webview_ = nullptr;
    QString shotPath_;
    bool closing_ = false;
    bool shownError_ = false;
    bool navFailed_ = false;
    bool webviewInitStarted_ = false;
    bool ctlReady_ = false;
    bool navigated_ = false;
};

// ------------------------------------------------------------------ 路径查找（原 Qt 版逻辑）
static QString findProjectRoot(const QString &appDir) {
    QStringList cands;
    const QString env = qEnvironmentVariable("MTKDL_ROOT");
    if (!env.isEmpty()) cands << env;
    cands << QDir::cleanPath(appDir + "/../..") << appDir
          << QDir::cleanPath(appDir + "/..") << QDir::currentPath();
    for (const QString &c : cands) {
        if (!c.isEmpty() && QFile::exists(QDir(c).filePath("backend/web_server.py")))
            return QDir::cleanPath(c);
    }
    return QString();
}

static QString findPython(const QString &root, const QString &appDir) {
    const QString env = qEnvironmentVariable("MTKDL_PYTHON");
    if (!env.isEmpty()) return env;
    const QStringList cfgs = {QDir(appDir).filePath("mtkdl.ini"), QDir(root).filePath("mtkdl.ini"),
                              QDir(root).filePath("_data/mtkdl.ini")};
    for (const QString &cf : cfgs) {
        QFile f(cf);
        if (!f.open(QIODevice::ReadOnly | QIODevice::Text)) continue;
        const QStringList lines = QString::fromUtf8(f.readAll()).split('\n');
        f.close();
        for (QString ln : lines) {
            ln = ln.trimmed();
            if (ln.startsWith('#') || ln.startsWith(';') || !ln.startsWith("python=")) continue;
            QString v = ln.mid(7).trimmed().remove('"');
            if (v.isEmpty()) continue;
            if (QFileInfo(v).isRelative()) v = QDir(QFileInfo(cf).absolutePath()).absoluteFilePath(v);
            v = QDir::cleanPath(v);
            if (QFile::exists(v)) return v;
        }
    }
    const QStringList cands = {
        QDir(root).filePath(".venv/Scripts/python.exe"),
        QDir(root).filePath("runtime/python.exe"),
        QDir(appDir).filePath("python.exe"),
        QDir::cleanPath(QDir(root).filePath("../MTK DeepLoader/.venv/Scripts/python.exe")),
    };
    for (const QString &c : cands) if (QFile::exists(c)) return QDir::cleanPath(c);
    return QStringLiteral("python");
}

// 最高权限：正常情况下 exe 内嵌的 app.manifest 已要求 requireAdministrator，
// Windows 会在进程创建前完成 UAC 提权；这里再做一层兜底（清单被剥离/旧构建时），
// 非提权启动会通过 ShellExecute("runas") 重新拉起自身，取消 UAC 则退出。
static bool isProcessElevated()
{
    HANDLE h = nullptr;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &h)) return false;
    TOKEN_ELEVATION te{};
    DWORD cb = sizeof(te);
    BOOL ok = GetTokenInformation(h, TokenElevation, &te, cb, &cb);
    CloseHandle(h);
    return ok && te.TokenIsElevated;
}

int main(int argc, char **argv) {
    if (!isProcessElevated()) {
        wchar_t exe[MAX_PATH] = {0};
        GetModuleFileNameW(nullptr, exe, MAX_PATH);
        HINSTANCE r = ShellExecuteW(nullptr, L"runas", exe, nullptr, nullptr, SW_SHOWNORMAL);
        if ((INT_PTR)r <= 32) {
            MessageBoxW(nullptr, L"本程序必须以管理员身份运行。\n\n请在弹出的用户账户控制窗口中点击「是」。",
                        L"MTKPreloader Tools", MB_OK | MB_ICONWARNING);
            return 1;
        }
        return 0;
    }
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    g_bootTimer.start();
    g_bootLog = QString::fromLocal8Bit(qgetenv("MTKDL_BOOT_TIMING"));
    bootMark("process-start elevated=1");
    QApplication app(argc, argv);
    app.setApplicationName("MTKDeepLoaderNext");
    app.setOrganizationName("Kazaf-DeepSeek harness");
    app.setApplicationDisplayName("MTKPreloader Tools");

    const QString appDir = QCoreApplication::applicationDirPath();
    const QString root = findProjectRoot(appDir);
    if (root.isEmpty()) {
        QMessageBox::critical(nullptr, "MTKPreloader Tools",
            "找不到 backend/web_server.py。\n\n请把 exe 留在 <项目>\\ui\\release\\ 下运行，"
            "或设置环境变量 MTKDL_ROOT 指向项目根目录。");
        return 2;
    }
    const QString python = findPython(root, appDir);
    const QString server = QDir(root).filePath("backend/web_server.py");
    WebWindow w(root, python, server);
    w.boot();
    bootMark("show-begin");
    w.show();
    bootMark("show-end");
    return app.exec();
}
