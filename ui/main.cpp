// MTK DeepLoader Next · v15 12 页 UI（Qt 6.8 Widgets / C++17 / MinGW）
// 连接 / 分区 / 备份 / 刷入 / GPT / super / 解包 / LK / 工具 / 大全 / 日志 / 设置
// 全部走 backend/server.py 的 JSON-RPC（stdio）。无真机验证：MTKDL_MOCK=1。
#include <QApplication>
#include <QFrame>
#include <QTimer>
#include <QWidget>
#include <QVBoxLayout>
#include <QHBoxLayout>
#include <QGridLayout>
#include <QLabel>
#include <QComboBox>
#include <QPushButton>
#include <QPlainTextEdit>
#include <QTextBrowser>
#include <QStackedWidget>
#include <QProcess>
#include <QProcessEnvironment>
#include <QLineEdit>
#include <QFile>
#include <QFileInfo>
#include <QDir>
#include <QMap>
#include <QList>
#include <QSet>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QJsonValue>
#include <QTableWidget>
#include <QHeaderView>
#include <QListWidget>
#include <QCheckBox>
#include <QScrollArea>
#include <QPainter>
#include <QLinearGradient>
#include <QRadialGradient>
#include <QClipboard>
#include <QGuiApplication>
#include <QStyle>
#include <QAbstractItemView>
#include <QDialog>
#include <QFileDialog>
#include <QMessageBox>
#include <QDesktopServices>
#include <QUrl>
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>
#include <QEasingCurve>
#include <QElapsedTimer>
#include <QResizeEvent>
#include <QConicalGradient>
#include <QCursor>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QRandomGenerator>
#include <QRegularExpression>
#include <QVector>
#include <QImage>
#include <cmath>
#include <functional>
#include "details.h"

// ------------------------------------------------------------------ helpers
static QString hsize(qint64 n)
{
    if (n >= 1024LL * 1024 * 1024) return QString::number(n / 1073741824.0, 'f', 2) + " GB";
    if (n >= 1024LL * 1024) return QString::number(n / 1048576.0, 'f', 1) + " MB";
    if (n >= 1024) return QString::number(n / 1024.0, 'f', 1) + " KB";
    return QString::number(n) + " B";
}

static QString errOf(const QJsonObject &o)
{
    if (!o.value("ok").toBool()) return o.value("error").toString();
    auto r = o.value("result").toObject();
    QString e = r.value("error").toString();
    return e;
}

static QColor lerpColor(const QColor &a, const QColor &b, qreal k)
{
    k = qBound(0.0, k, 1.0);
    return QColor(int(a.red() + (b.red() - a.red()) * k),
                  int(a.green() + (b.green() - a.green()) * k),
                  int(a.blue() + (b.blue() - a.blue()) * k),
                  int(a.alpha() + (b.alpha() - a.alpha()) * k));
}

// 连接状态圆环：idle 静态点 · connecting 旋转弧 · connected 呼吸光环 · error 叉
class StateRing : public QWidget {
public:
    explicit StateRing(QWidget *parent = nullptr) : QWidget(parent) {
        setFixedSize(62, 62);
        setAttribute(Qt::WA_TransparentForMouseEvents, true);
    }
    void setMode(int m) { if (mode != m) { mode = m; phase = 0; update(); } }
    void tick(qreal t, qreal dt) { time = t; phase += dt; update(); }
protected:
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, true);
        const QRectF r = QRectF(rect()).adjusted(10, 10, -10, -10);
        const QColor c = mode == 2 ? QColor("#34d399") : mode == 3 ? QColor("#fb7185")
                        : mode == 1 ? QColor("#7cc4ff") : QColor("#5b7196");
        QRadialGradient rg(r.center(), r.width() * 0.95);
        rg.setColorAt(0, QColor(c.red(), c.green(), c.blue(), mode == 0 ? 28 : 75));
        rg.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0));
        p.setPen(Qt::NoPen); p.setBrush(rg);
        p.drawEllipse(QRectF(rect()));
        if (mode == 1) {
            p.setBrush(Qt::NoBrush);
            p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), 60), 4));
            p.drawEllipse(r);
            p.setPen(QPen(c, 4, Qt::SolidLine, Qt::RoundCap));
            p.drawArc(r, int(-phase * 300 * 16), int(110 * 16));
        } else if (mode == 2) {
            const qreal k = 0.5 + 0.5 * std::sin(time * 2.6);
            p.setBrush(Qt::NoBrush);
            p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), int(80 + 130 * k)), 3));
            p.drawEllipse(r);
            p.setPen(Qt::NoPen); p.setBrush(c);
            const qreal rad = 6.0 + 1.6 * k;
            p.drawEllipse(r.center(), rad, rad);
        } else if (mode == 3) {
            p.setBrush(Qt::NoBrush);
            p.setPen(QPen(c, 4, Qt::SolidLine, Qt::RoundCap));
            p.drawEllipse(r);
            const QPointF ctr = r.center(); const qreal d = 6;
            p.drawLine(ctr + QPointF(-d, -d), ctr + QPointF(d, d));
            p.drawLine(ctr + QPointF(-d, d), ctr + QPointF(d, -d));
        } else {
            p.setPen(Qt::NoPen); p.setBrush(QColor(c.red(), c.green(), c.blue(), 160));
            p.drawEllipse(r.center(), 5, 5);
        }
    }
private:
    int mode = 0;
    qreal phase = 0, time = 0;
};

// 鼠标透镜：跟随指针的玻璃圆（HTML 的 #lens）。放在最上层、鼠标穿透。
class FxOverlay : public QWidget {
public:
    explicit FxOverlay(QWidget *parent) : QWidget(parent) {
        setAttribute(Qt::WA_TransparentForMouseEvents, true);
    }
    void setLens(const QPointF &p, bool visible, bool light) {
        const bool same = (visible == showLens) && (light == lightMode)
                          && qAbs(p.x() - lens.x()) < 0.4 && qAbs(p.y() - lens.y()) < 0.4;
        if (same) return;                       // 指针没动 → 不重绘（省 CPU）
        QRect upd((lens - QPointF(66, 66)).toPoint(), QSize(132, 132));
        lens = p; showLens = visible; lightMode = light;
        if (visible) upd = upd.united(QRect((p - QPointF(66, 66)).toPoint(), QSize(132, 132)));
        update(upd.intersected(rect()));
    }
protected:
    void paintEvent(QPaintEvent *) override {
        if (!showLens) return;
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, true);
        const qreal R = 58;
        QRadialGradient rg(lens, R);
        rg.setColorAt(0, QColor(255, 255, 255, lightMode ? 26 : 20));
        rg.setColorAt(0.72, QColor(140, 205, 255, lightMode ? 22 : 18));
        rg.setColorAt(1, QColor(140, 205, 255, 0));
        p.setPen(Qt::NoPen); p.setBrush(rg);
        p.drawEllipse(lens, R, R);
        p.setBrush(Qt::NoBrush);
        p.setPen(QPen(QColor(255, 255, 255, lightMode ? 130 : 70), 1.3));
        p.drawEllipse(lens, R - 2, R - 2);
        p.setPen(QPen(QColor(255, 255, 255, 34), 1));
        p.drawEllipse(lens, R - 13, R - 13);
    }
private:
    QPointF lens{-300, -300};
    bool showLens = false, lightMode = false;
};

// 点击波纹（HTML 的 .ripple）
class Ripple : public QWidget {
public:
    Ripple(QWidget *parent, const QPointF &pos) : QWidget(parent), center(pos) {
        setAttribute(Qt::WA_TransparentForMouseEvents, true);
        setGeometry(0, 0, parent->width(), parent->height());
        maxrad = qMax(parent->width(), parent->height()) * 1.2;
        show();
        timer = new QTimer(this);
        timer->setInterval(16);
        connect(timer, &QTimer::timeout, this, [this] {
            progress += 0.085;
            if (progress >= 1.0) { deleteLater(); return; }
            update();
        });
        timer->start();
    }
protected:
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, true);
        const qreal rad = maxrad * (0.08 + 0.92 * progress);
        const int a = int(120 * (1 - progress));
        QRadialGradient g(center, rad);
        g.setColorAt(0, QColor(255, 255, 255, a));
        g.setColorAt(0.65, QColor(255, 255, 255, int(a * 0.5)));
        g.setColorAt(1, QColor(255, 255, 255, 0));
        p.setPen(Qt::NoPen); p.setBrush(g);
        p.drawEllipse(center, rad, rad);
    }
private:
    QPointF center;
    qreal progress = 0, maxrad = 200;
    QTimer *timer = nullptr;
};

// 刷入页的进度环 + ticker（HTML 的 .ring / #ringVal / .ticker）
class RingGauge : public QWidget {
public:
    explicit RingGauge(QWidget *parent = nullptr) : QWidget(parent) { setFixedSize(214, 190); setAttribute(Qt::WA_TransparentForMouseEvents, true); }
    void setValue(qreal v) { target = qBound<qreal>(0.0, v, 1.0); }
    void setActive(bool a) { active = a; update(); }
    void setCaption(const QString &c) { caption = c; update(); }
    void setLight(bool l) { light = l; update(); }
    void tick(qreal dt) {
        const qreal k = 1.0 - std::exp(-dt * 5.0);
        if (qAbs(target - cur) > 0.0004) {
            cur += (target - cur) * k;
            if (qAbs(target - cur) <= 0.002) cur = target;
            update();
        }
    }
protected:
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, true);
        const QRectF area(37, 8, 140, 140);
        const QRectF rr = area.adjusted(10, 10, -10, -10);
        p.setBrush(Qt::NoBrush);
        p.setPen(QPen(QColor(255, 255, 255, light ? 70 : 26), 8, Qt::SolidLine, Qt::RoundCap));
        p.drawEllipse(rr);
        if (cur > 0.002) {
            QConicalGradient cg(rr.center(), 90);
            cg.setColorAt(0.0, QColor("#7cc4ff"));
            cg.setColorAt(0.45, QColor("#5eead4"));
            cg.setColorAt(1.0, QColor("#c4b5fd"));
            p.setPen(QPen(QBrush(cg), 8, Qt::SolidLine, Qt::RoundCap));
            p.drawArc(rr, 90 * 16, -int(cur * 360 * 16));
        }
        QFont f = p.font();
        f.setPixelSize(28); f.setBold(true); p.setFont(f);
        p.setPen(light ? QColor("#10233c") : QColor("#eef4ff"));
        p.drawText(area, Qt::AlignCenter, QString::number(qRound(cur * 100)) + "%");
        f.setPixelSize(11); f.setBold(false); p.setFont(f);
        p.setPen(light ? QColor("#51678a") : QColor("#93a4c4"));
        QString cap = caption;
        if (cap.size() > 40) cap = cap.left(38) + QString::fromUtf8("…");
        p.drawText(QRectF(0, 148, width(), 34), Qt::AlignHCenter | Qt::AlignTop, cap);
    }
private:
    qreal cur = 0, target = 0;
    bool active = false, light = false;
    QString caption = QString::fromUtf8("待写入 · 选 images 目录 → 生成计划");
};

// ---------------------------------------------------------------------- RPC
class Rpc : public QObject {
    Q_OBJECT
public:
    explicit Rpc(QObject *parent = nullptr) : QObject(parent), proc(new QProcess(this)) {
        connect(proc, &QProcess::readyReadStandardOutput, this, &Rpc::onOut);
        connect(proc, &QProcess::readyReadStandardError, this, [this] {
            auto d = proc->readAllStandardError();
            if (!d.trimmed().isEmpty()) emit logText(QString::fromUtf8(d));
        });
        connect(proc, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), this,
                [this](int code, QProcess::ExitStatus) { emit logText(QString("[backend exited] code=%1").arg(code)); });
        connect(proc, &QProcess::errorOccurred, this, [this](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart)
                emit logText("[backend] 启动失败：" + proc->errorString() + "（检查 MTKDL_PYTHON / mtkdl.ini）");
        });
    }
    void start(const QString &python, const QString &script) {
        QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
        env.insert("PYTHONIOENCODING", "utf-8"); env.insert("PYTHONUTF8", "1"); env.insert("PYTHONUNBUFFERED", "1");
        proc->setProcessEnvironment(env);
        proc->setWorkingDirectory(QFileInfo(script).absolutePath());
        proc->start(python, QStringList() << script);
    }
    void call(const QString &method, const QJsonObject &params, std::function<void(const QJsonObject &)> cb) {
        int id = nextId++;
        if (cb) waiters[id] = cb;
        QJsonObject o;
        o["id"] = id; o["method"] = method; o["params"] = params;
        proc->write(QJsonDocument(o).toJson(QJsonDocument::Compact) + "\n");
        proc->waitForBytesWritten(100);
    }
signals:
    void logText(const QString &s);
private slots:
    void onOut() {
        buf += proc->readAllStandardOutput();
        int idx;
        while ((idx = buf.indexOf('\n')) >= 0) {
            QByteArray line = buf.left(idx).trimmed();
            buf.remove(0, idx + 1);
            if (line.isEmpty()) continue;
            QJsonParseError err;
            QJsonDocument doc = QJsonDocument::fromJson(line, &err);
            if (err.error != QJsonParseError::NoError) { emit logText(QString::fromUtf8(line)); continue; }
            QJsonObject o = doc.object();
            if (o.contains("id")) {
                int id = o.value("id").toInt();
                if (waiters.contains(id)) { auto cb = waiters.take(id); cb(o); }
            } else if (o.value("event").toString() == "log") {
                emit logText(o.value("line").toString());
            }
        }
    }
private:
    QProcess *proc;
    QByteArray buf;
    int nextId = 1;
    QMap<int, std::function<void(const QJsonObject &)>> waiters;
};

// ----------------------------------------------------------------------- QSS
static const char *kQssDark = R"(
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans SC", "Segoe UI", sans-serif; color: #eef4ff; font-size: 12px; }
QLabel#h1 { font-size: 25px; font-weight: 800; }
QLabel#sub { color: #93a4c4; font-size: 12px; }
QLabel#brand { font-size: 17px; font-weight: 700; }
QLabel#brandSub { color: #7e8fae; font-size: 10px; }
QLabel#chip { border: 1px solid rgba(140,175,255,70); border-radius: 12px; padding: 4px 12px; color: #9fb2d3; }
QLabel#chipOn { border: 1px solid rgba(52,211,153,150); border-radius: 12px; padding: 4px 12px; color: #34d399; }
QLabel#chipWarn { border: 1px solid rgba(251,113,133,150); border-radius: 12px; padding: 4px 12px; color: #fb7185; }
QFrame#card { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(42, 60, 100, 230), stop:0.3 rgba(24, 38, 70, 220), stop:1 rgba(15, 25, 48, 226)); border: 1px solid rgba(140, 175, 255, 70); border-radius: 14px; }
QFrame#card:hover { border-color: rgba(160, 205, 255, 130); background: rgba(28, 42, 76, 225); }
QPushButton#icbtn { border-radius: 17px; padding: 0; font-size: 15px; background: rgba(255,255,255,16); border: 1px solid rgba(140,175,255,70); }
QPushButton#icbtn:hover { background: rgba(124,196,255,40); }
QPushButton#detailbtn { border-radius: 13px; padding: 4px 13px; font-size: 11px; color: #9fc4ee; border: 1px solid rgba(140,175,255,80); background: rgba(124,196,255,16); }
QPushButton#detailbtn:hover { background: rgba(124,196,255,40); color: #eaf3ff; }
QPushButton#detailClose { border-radius: 15px; padding: 0; font-size: 13px; }
QLabel#cardTitle { font-size: 14px; font-weight: 700; }
QLabel#muted { color: #93a4c4; }
QLabel#ok { color: #34d399; }
QLabel#bad { color: #fb7185; }
QLabel#status { color: #9fb2d3; padding: 2px 4px; }
QLabel#warn { color: #fbbf24; }
QComboBox { background: rgba(255,255,255,16); border: 1px solid rgba(140,175,255,60); border-radius: 8px;
            padding: 5px 10px; min-height: 22px; }
QComboBox QAbstractItemView { background: #101b33; border: 1px solid #3a568c; selection-background-color: #24446f; }
QLineEdit { background: rgba(255,255,255,16); border: 1px solid rgba(140,175,255,60); border-radius: 8px; padding: 6px 9px; }
QLineEdit:focus { border-color: #7cc4ff; }
QPushButton { background: rgba(255,255,255,18); border: 1px solid rgba(140,175,255,70); border-radius: 10px;
              padding: 7px 13px; font-weight: 600; }
QPushButton:hover { background: rgba(124,196,255,40); }
QPushButton:disabled { color: #61728e; }
QPushButton#primary { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7cc4ff, stop:1 #5eead4); color: #04121f; border: none; font-weight: 700; }
QPushButton:pressed { background: rgba(124,196,255,70); }
QPushButton#primary:disabled { background: #3c5a78; color: #a9bdd2; }
QPushButton#danger { background: rgba(251,113,133,40); border: 1px solid rgba(251,113,133,130); color: #fecdd3; }
QPushButton[nav="true"] { background: transparent; border: 1px solid transparent; color: #93a4c4; border-radius: 12px; padding: 5px 11px; font-weight: 600; }
QPushButton[nav="true"]:hover { color: #eef4ff; background: rgba(124,196,255,26); }
QPushButton[nav="true"]:checked { background: transparent; color: #04121f; border-color: transparent; }
QPlainTextEdit { background: rgba(8,14,30,220); border: 1px solid rgba(140,175,255,45); border-radius: 10px;
                 color: #9fb2d3; font-family: Consolas, monospace; font-size: 11px; }
QTextBrowser { background: rgba(8,14,30,200); border: 1px solid rgba(140,175,255,45); border-radius: 10px; padding: 6px; }
QTableWidget { background: rgba(8,14,30,190); alternate-background-color: rgba(255,255,255,8);
               border: 1px solid rgba(140,175,255,45); border-radius: 10px;
               gridline-color: rgba(140,175,255,28); selection-background-color: rgba(124,196,255,70); selection-color: #eef4ff; }
QTableWidget::item { padding: 3px 5px; }
QHeaderView::section { background: rgba(20,32,60,200); color: #93a4c4; border: none;
                       border-bottom: 1px solid rgba(140,175,255,45); padding: 5px; font-weight: 600; }
QTableCornerButton::section { background: transparent; border: none; }
QListWidget { background: rgba(8,14,30,190); border: 1px solid rgba(140,175,255,45); border-radius: 10px; padding: 4px; }
QListWidget::item { padding: 6px 8px; border-radius: 6px; }
QListWidget::item:selected { background: rgba(124,196,255,55); }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(140,175,255,80); border-radius: 4px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #5a7bb5; border-radius: 4px; background: rgba(255,255,255,20); }
QCheckBox::indicator:checked { background: #7cc4ff; border-color: #7cc4ff; }
QLabel#toast { background: rgba(10,20,40,242); border: 1px solid rgba(124,196,255,150); border-radius: 15px;
               padding: 7px 18px; color: #eaf3ff; font-weight: 600; }
)";

static const char *kQssLight = R"(
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans SC", "Segoe UI", sans-serif; color: #10233c; font-size: 12px; }
QLabel#h1 { font-size: 25px; font-weight: 800; color: #0c1c33; }
QLabel#sub { color: #51678a; font-size: 12px; }
QLabel#brand { font-size: 17px; font-weight: 700; color: #0c1c33; }
QLabel#brandSub { color: #63799a; font-size: 10px; }
QLabel#chip { border: 1px solid rgba(50,90,150,90); border-radius: 12px; padding: 4px 12px; color: #37547a; }
QLabel#chipOn { border: 1px solid rgba(5,150,105,150); border-radius: 12px; padding: 4px 12px; color: #047857; }
QLabel#chipWarn { border: 1px solid rgba(190,18,60,150); border-radius: 12px; padding: 4px 12px; color: #be123c; }
QFrame#card { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(255, 255, 255, 246), stop:1 rgba(238, 245, 255, 235)); border: 1px solid rgba(60, 100, 170, 65); border-radius: 14px; }
QFrame#card:hover { border-color: rgba(43, 127, 212, 140); background: rgba(255, 255, 255, 246); }
QPushButton#icbtn { border-radius: 17px; padding: 0; font-size: 15px; background: rgba(40,90,160,18); border: 1px solid rgba(60,100,170,90); }
QPushButton#icbtn:hover { background: rgba(40,120,220,40); }
QPushButton#detailbtn { border-radius: 13px; padding: 4px 13px; font-size: 11px; color: #2b5d97; border: 1px solid rgba(60,100,170,90); background: rgba(40,90,160,18); }
QPushButton#detailbtn:hover { background: rgba(40,120,220,40); color: #10233c; }
QPushButton#detailClose { border-radius: 15px; padding: 0; font-size: 13px; }
QLabel#cardTitle { font-size: 14px; font-weight: 700; color: #0c1c33; }
QLabel#muted { color: #51678a; }
QLabel#ok { color: #047857; }
QLabel#bad { color: #be123c; }
QLabel#status { color: #37547a; padding: 2px 4px; }
QLabel#warn { color: #b45309; }
QComboBox { background: rgba(255,255,255,230); border: 1px solid rgba(60,100,170,70); border-radius: 8px;
            padding: 5px 10px; min-height: 22px; color: #10233c; }
QComboBox QAbstractItemView { background: #ffffff; border: 1px solid #9db4d4; selection-background-color: #cfe5ff; color: #10233c; }
QLineEdit { background: rgba(255,255,255,235); border: 1px solid rgba(60,100,170,80); border-radius: 8px; padding: 6px 9px; color: #10233c; }
QLineEdit:focus { border-color: #2b7fd4; }
QPushButton { background: rgba(40,90,160,18); border: 1px solid rgba(60,100,170,90); border-radius: 10px;
              padding: 7px 13px; font-weight: 600; color: #10233c; }
QPushButton:hover { background: rgba(40,120,220,40); }
QPushButton:disabled { color: #90a3bd; }
QPushButton#primary { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2b7fd4, stop:1 #0ea5e9); color: #ffffff; border: none; font-weight: 700; }
QPushButton:pressed { background: rgba(40,120,220,60); }
QPushButton#primary:disabled { background: #a9c4e2; color: #eef4fb; }
QPushButton#danger { background: rgba(190,18,60,25); border: 1px solid rgba(190,18,60,120); color: #be123c; }
QPushButton[nav="true"] { background: transparent; border: 1px solid transparent; color: #51678a; border-radius: 12px; padding: 5px 11px; font-weight: 600; }
QPushButton[nav="true"]:hover { color: #0c1c33; background: rgba(40,120,220,26); }
QPushButton[nav="true"]:checked { background: transparent; color: #ffffff; border-color: transparent; }
QPlainTextEdit { background: rgba(255,255,255,235); border: 1px solid rgba(60,100,170,70); border-radius: 10px;
                 color: #1b3550; font-family: Consolas, monospace; font-size: 11px; }
QTextBrowser { background: rgba(255,255,255,235); border: 1px solid rgba(60,100,170,70); border-radius: 10px; padding: 6px; }
QTableWidget { background: rgba(255,255,255,235); alternate-background-color: rgba(40,90,160,10);
               border: 1px solid rgba(60,100,170,70); border-radius: 10px;
               gridline-color: rgba(60,100,170,40); selection-background-color: rgba(43,127,212,70); selection-color: #0c1c33; }
QTableWidget::item { padding: 3px 5px; }
QHeaderView::section { background: rgba(225,235,250,240); color: #37547a; border: none;
                       border-bottom: 1px solid rgba(60,100,170,70); padding: 5px; font-weight: 600; }
QTableCornerButton::section { background: transparent; border: none; }
QListWidget { background: rgba(255,255,255,235); border: 1px solid rgba(60,100,170,70); border-radius: 10px; padding: 4px; }
QListWidget::item { padding: 6px 8px; border-radius: 6px; }
QListWidget::item:selected { background: rgba(43,127,212,60); }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(60,100,170,90); border-radius: 4px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #6c88ad; border-radius: 4px; background: #ffffff; }
QCheckBox::indicator:checked { background: #2b7fd4; border-color: #2b7fd4; }
QLabel#toast { background: rgba(255,255,255,246); border: 1px solid rgba(43,127,212,150); border-radius: 15px;
               padding: 7px 18px; color: #0c1c33; font-weight: 600; }
)";

// ----------------------------------------------------------------- MainWindow
class MainWindow : public QWidget {
public:
    MainWindow(const QString &python, const QString &serverScript, QWidget *parent = nullptr)
        : QWidget(parent), python(python), script(serverScript) {
        setObjectName("root");
        setWindowTitle("MTK DeepLoader Next · v15");
        resize(1280, 840);
        setStyleSheet(kQssDark);
        build();
        bgTargetsFor(tgtA, tgtB, tgtGlow);
        curA = tgtA; curB = tgtB; curGlow = tgtGlow;
        wire();
    }
    bool selfCheckOk = false;

protected:
    // 状态驱动 + 漂浮光斑的动画背景（代替 v15 HTML 的 drift/breath/ring 动效）
    void paintEvent(QPaintEvent *) override {
        QPainter out(this);
        // 分层缓存：bgBase（1/2 分辨率）= 渐变 + orbs + 网格 + 光斑 + 光晕 + 暗角，只在 ~6fps /
        // 状态过渡 / 指针移动时重画；每帧只贴 bgBase + 画 54 粒子 + dock 滑光（轻量）。
        const QSize halfSize(qMax(1, width() / 2), qMax(1, height() / 2));
        if (bgBase.size() != halfSize) {
            bgBase = QImage(halfSize, QImage::Format_ARGB32_Premultiplied);
            bgBaseValid = false;
            bgDirty = true;
        }
        const bool transition = (curA != tgtA) || (curB != tgtB) || (curGlow != tgtGlow);
        const qreal dpx = pointerPos.x() - bgBasePointer.x(), dpy = pointerPos.y() - bgBasePointer.y();
        const bool moved = (std::abs(dpx) + std::abs(dpy)) > 1.5;
        const bool rebuild = !bgBaseValid || bgDirty || transition || moved;
        const qreal t = animClock.isValid() ? animClock.elapsed() / 1000.0 : 0.0;
        if (rebuild) {
        QPainter p(&bgBase);
        p.setRenderHint(QPainter::Antialiasing, true);
        p.scale(qreal(width()) / halfSize.width(), qreal(height()) / halfSize.height());
        QLinearGradient g(0, 0, width(), height());
        g.setColorAt(0, curA); g.setColorAt(1, curB);
        p.fillRect(rect(), g);

        // 4 个缓慢漂移的柔光球（v15 HTML 的 .o1-.o4 drift 动画）
        struct Orb { qreal cx, cy, ax, ay, sx, sy, ph, rad, alpha; int cr, cg, cb; };
        static const Orb orbs[4] = {
            {0.82, 0.10, 0.060, 0.045, 0.11, 0.09, 0.0, 0.62, 0.30, 124, 196, 255},
            {0.12, 0.24, 0.050, 0.070, 0.09, 0.13, 1.7, 0.52, 0.24, 167, 139, 250},
            {0.72, 0.86, 0.070, 0.050, 0.08, 0.10, 3.1, 0.56, 0.20, 94, 234, 212},
            {0.08, 0.86, 0.050, 0.040, 0.12, 0.07, 4.4, 0.44, 0.16, 244, 114, 182},
        };
        const qreal mul = lightTheme ? 1.5 : 1.0;
        for (int oi = 0; oi < 4; ++oi) {
            const Orb &o = orbs[oi];
            const qreal x = (o.cx + o.ax * std::sin(t * o.sx + o.ph)) * width() - orbParX * (oi + 1) * 7;
            const qreal y = (o.cy + o.ay * std::cos(t * o.sy + o.ph)) * height() - orbParY * (oi + 1) * 7;
            QRadialGradient rg(QPointF(x, y), o.rad * qMax(width(), height()));
            rg.setColorAt(0, QColor(o.cr, o.cg, o.cb, int(255 * o.alpha * mul)));
            rg.setColorAt(0.55, QColor(o.cr, o.cg, o.cb, int(255 * o.alpha * mul * 0.35)));
            rg.setColorAt(1, QColor(o.cr, o.cg, o.cb, 0));
            const qreal R = o.rad * qMax(width(), height());
            p.fillRect(QRectF(x - R, y - R, 2 * R, 2 * R), rg);   // 只填 orb 包围盒，不整屏
        }
        // 指针光斑（HTML #spot 560px）
        {
            QRadialGradient sp(pointerPos, 560);
            const QColor sc = lightTheme ? QColor(37, 99, 235, 26) : QColor(124, 196, 255, 40);
            sp.setColorAt(0, sc);
            sp.setColorAt(0.68, QColor(sc.red(), sc.green(), sc.blue(), 0));
            sp.setColorAt(1, QColor(sc.red(), sc.green(), sc.blue(), 0));
            p.fillRect(QRectF(pointerPos.x() - 560, pointerPos.y() - 560, 1120, 1120), sp);
        }
        // 状态光晕
        const QColor glow = curGlow;
        QRadialGradient rg(QPointF(width() * 0.82, height() * 0.08), qMax(width(), height()) * 0.7);
        rg.setColorAt(0, glow);
        rg.setColorAt(1, QColor(glow.red(), glow.green(), glow.blue(), 0));
        p.fillRect(rect(), rg);
        QRadialGradient rg2(QPointF(width() * 0.08, height() * 0.95), qMax(width(), height()) * 0.55);
        rg2.setColorAt(0, QColor(glow.red(), glow.green(), glow.blue(), glow.alpha() / 2));
        rg2.setColorAt(1, QColor(glow.red(), glow.green(), glow.blue(), 0));
        p.fillRect(rect(), rg2);
        // 暗角（HTML #vignette）
        {
            QRadialGradient vg(QPointF(width() * 0.5, height() * 0.4), qMax(width(), height()) * 0.85);
            vg.setColorAt(0.0, QColor(0, 0, 0, 0));
            vg.setColorAt(0.62, QColor(0, 0, 0, 0));
            vg.setColorAt(1.0, lightTheme ? QColor(20, 40, 80, 26) : QColor(0, 0, 0, 120));
            p.fillRect(rect(), vg);
        }
        bgBaseValid = true;
        bgBasePointer = pointerPos;
        bgDirty = false;
        }   // rebuild
        // 贴回整屏（全分辨率）
        out.drawImage(rect(), bgBase);
        out.setRenderHint(QPainter::Antialiasing, true);
        // 网格（HTML .grid）—— 全分辨率 1px 细线，画在贴回之后（便宜且清晰）
        {
            out.setPen(QPen(lightTheme ? QColor(30, 60, 120, 13) : QColor(255, 255, 255, 9), 1));
            for (int x = 0; x < width(); x += 64) out.drawLine(x, 0, x, height());
            for (int y = 0; y < height(); y += 64) out.drawLine(0, y, width(), y);
        }
        // 粒子网络（HTML #fx canvas：54 粒子 + 150px 连线）—— 每帧全分辨率，开销很小
        {
            int cr = 124, cg = 196, cb = 255;
            if (bgState == Bg::Error) { cr = 251; cg = 113; cb = 133; }
            else if (bgState == Bg::Connected) { cr = 94; cg = 234; cb = 212; }
            const qreal pa = bgState == Bg::Connecting ? 0.50 : bgState == Bg::Busy ? 0.52
                            : bgState == Bg::Error ? 0.40 : 0.26;
            const int n = fxParts.size();
            for (int i = 0; i < n; ++i) {
                const FXPart &a = fxParts[i];
                for (int j = i + 1; j < n; ++j) {
                    const FXPart &b = fxParts[j];
                    const qreal dx = (a.x - b.x) * width(), dy = (a.y - b.y) * height();
                    const qreal d = std::sqrt(dx * dx + dy * dy);
                    if (d < 150) {
                        out.setPen(QPen(QColor(cr, cg, cb, int(255 * pa * 0.35 * (1 - d / 150))), 1));
                        out.drawLine(QPointF(a.x * width(), a.y * height()), QPointF(b.x * width(), b.y * height()));
                    }
                }
            }
            out.setPen(Qt::NoPen);
            out.setBrush(QColor(cr, cg, cb, int(255 * pa)));
            for (const FXPart &a : fxParts)
                out.drawEllipse(QPointF(a.x * width(), a.y * height()), 1.5, 1.5);
            out.setBrush(Qt::NoBrush);
        }
        if (dockGlowInit && dockGlow.width() > 1) {
            out.setPen(Qt::NoPen);
            out.setBrush(QColor(124, 196, 255, 46));
            out.drawRoundedRect(dockGlow.adjusted(-3, -3, 3, 3), (dockGlow.height() + 6) / 2, (dockGlow.height() + 6) / 2);
            QLinearGradient lg(dockGlow.topLeft(), dockGlow.bottomRight());
            lg.setColorAt(0, lightTheme ? QColor("#2b7fd4") : QColor("#7cc4ff"));
            lg.setColorAt(1, lightTheme ? QColor("#38bdf8") : QColor("#5eead4"));
            out.setBrush(lg);
            out.drawRoundedRect(dockGlow, dockGlow.height() / 2, dockGlow.height() / 2);
        }
    }
    void resizeEvent(QResizeEvent *e) override {
        QWidget::resizeEvent(e);
        if (toastLab && toastLab->isVisible())
            toastLab->move((width() - toastLab->width()) / 2, height() - toastLab->height() - 46);
        if (fxOverlay) fxOverlay->setGeometry(rect());
    }
    void keyPressEvent(QKeyEvent *e) override;
    bool eventFilter(QObject *o, QEvent *e) override;

private:
    enum class Bg { Idle, Connecting, Connected, Busy, Error };

    QString python, script;
    Rpc *rpc = nullptr;
    bool connected = false;
    bool lightTheme = false;
    Bg bgState = Bg::Idle;

    // ---- 动画（v15 HTML 的 drift / reveal / ring / toast）
    QTimer *animTimer = nullptr;
    QElapsedTimer animClock;
    qreal animLastT = 0;
    QColor curA, curB, curGlow, tgtA, tgtB, tgtGlow;
    QGraphicsOpacityEffect *pageFx = nullptr;
    QPropertyAnimation *pageAnim = nullptr;
    QPropertyAnimation *slideAnim = nullptr;
    QLabel *toastLab = nullptr;
    QGraphicsOpacityEffect *toastFx = nullptr;
    QPropertyAnimation *toastAnim = nullptr;
    QTimer *toastTimer = nullptr;
    StateRing *stateRing = nullptr;

    // ---- v15 HTML 交互层：粒子 / 指针光斑 / 透镜 / dock 滑光 / 逐块 reveal / 详细弹窗
    struct FXPart { qreal x, y, a, sp; };
    QVector<FXPart> fxParts;
    QPointF pointerPos{640, 320}, lensPos{640, 320};
    qreal orbParX = 0, orbParY = 0;
    QRectF dockGlow;
    bool dockGlowInit = false;
    int navActive = 0;
    bool navSwitching = false;
    FxOverlay *fxOverlay = nullptr;
    RingGauge *ringGauge = nullptr;
    QList<QPropertyAnimation *> revealAnims;
    QList<QGraphicsOpacityEffect *> revealFx;
    QWidget *detailTrigger = nullptr;
    QImage bgBase;                   // 1/2 分辨率静态背景层缓存
    bool bgBaseValid = false;
    QPointF bgBasePointer{-999, -999};
    int bgTick = 0;
    bool bgDirty = true;
    int idleTick = 0;
    QTimer *logFlushTimer = nullptr; // 日志批量刷新
    QStringList logPending;
    int logChars = 0;

    QString selfTestDir;
    bool selfTestMode = false, selfTestStarted = false;
    bool selfTestDeepMode = false;
    QStringList selfTestResults;
    int selfTestShotCount = 0;
    int selfTestChecks = 0;

    QStringList navNames;
    QList<QPushButton *> navBtns;
    QStackedWidget *stack = nullptr;
    QLabel *stateChip = nullptr, *statusLab = nullptr;

    // connect
    QComboBox *modeBox = nullptr, *viaBox = nullptr, *portBox = nullptr, *daBox = nullptr, *authBox = nullptr, *preBox = nullptr;
    QLabel *stateLab = nullptr, *checksLab = nullptr;
    QPushButton *connectBtn = nullptr, *disconnectBtn = nullptr, *scanBtn = nullptr;
    QPlainTextEdit *logBox = nullptr;
    QLineEdit *cmdEdit = nullptr;
    QJsonObject lastOptions;

    // partitions
    QTableWidget *partTable = nullptr;
    QLineEdit *partFilter = nullptr, *partName = nullptr, *partPath = nullptr;
    QLabel *partCountLab = nullptr;
    QPushButton *partReadBtn = nullptr, *partWriteBtn = nullptr, *partEraseBtn = nullptr;
    QJsonArray partArr;

    // backup
    QTableWidget *bkTable = nullptr;
    QLineEdit *bkDir = nullptr;
    QLabel *bkStatus = nullptr;
    QCheckBox *bkIncludeUserdata = nullptr;
    QPushButton *bkBackupBtn = nullptr, *bkVerifyBtn = nullptr, *bkRestoreBtn = nullptr;
    QStringList criticalParts;

    // flash
    QLineEdit *flDir = nullptr;
    QTableWidget *flTable = nullptr;
    QLabel *flInfo = nullptr;
    QPushButton *flPlanBtn = nullptr, *flFlashBtn = nullptr;
    QString flPlanDir;

    // GPT
    QLineEdit *gptDir = nullptr, *gptScatter = nullptr;
    QPlainTextEdit *gptOut = nullptr;
    QPushButton *gptVerifyBtn = nullptr, *gptBackupBtn = nullptr;
    QPushButton *gptVerifyDirBtn = nullptr, *gptRestoreBtn = nullptr, *gptRebuildBtn = nullptr;

    // super
    QLineEdit *supImg = nullptr, *supOut = nullptr, *supDef = nullptr, *supFullota = nullptr;
    QTableWidget *supTable = nullptr;
    QLabel *supStatus = nullptr;
    QPushButton *supInfoBtn = nullptr, *supExtractBtn = nullptr, *supPackBtn = nullptr;

    // payload
    QLineEdit *plPath = nullptr, *plOut = nullptr;
    QTableWidget *plTable = nullptr;
    QLabel *plStatus = nullptr;
    QPushButton *plInfoBtn = nullptr, *plExtractBtn = nullptr;

    // LK
    QLineEdit *lkPath = nullptr, *lkOut = nullptr;
    QCheckBox *lkLock = nullptr, *lkOrange = nullptr, *lkWp = nullptr;
    QTableWidget *lkTable = nullptr;
    QLabel *lkStatus = nullptr;
    QPlainTextEdit *lkLog = nullptr;
    QPushButton *lkAnalyzeBtn = nullptr, *lkPatchBtn = nullptr;

    // catalog
    QLineEdit *catSearch = nullptr;
    QComboBox *catFilter = nullptr;
    QListWidget *catList = nullptr;
    QTextBrowser *catDetail = nullptr;
    QLabel *catCountLab = nullptr;
    QJsonArray catFeatures;
    bool catLoaded = false;

    // log page
    QPlainTextEdit *logView = nullptr;
    QLabel *logCountLab = nullptr;

    // settings
    QComboBox *themeBox = nullptr;
    QLabel *settingsSelfCheckLab = nullptr;
    QLabel *envLab = nullptr;
    QPushButton *cmdRunBtn = nullptr;

    // ------------------------------------------------------------ small utils
    QWidget *pageHeader(int idx) {
        auto *w = new QWidget;
        auto *h = new QHBoxLayout(w); h->setContentsMargins(0, 0, 0, 0); h->setSpacing(8);
        auto *v = new QVBoxLayout; v->setSpacing(2);
        auto *t = new QLabel(navNames[idx]); t->setObjectName("h1"); v->addWidget(t);
        auto *s = new QLabel(pageSubs[idx]); s->setObjectName("sub"); s->setWordWrap(true); v->addWidget(s);
        h->addLayout(v, 1);
        if (idx <= 8) {   // v15 的「详细」按钮 + 液态展开弹窗
            auto *d = new QPushButton(QString::fromUtf8("详细"));
            d->setObjectName("detailbtn");
            d->setToolTip(QString::fromUtf8("看这一页的原理 / 注意事项"));
            connect(d, &QPushButton::clicked, this, [this, idx, d] { detailTrigger = d; openDetail(idx); });
            h->addWidget(d, 0, Qt::AlignTop);
        }
        return w;
    }
    QFrame *card(const QString &title, QVBoxLayout *&body) {
        auto *f = new QFrame; f->setObjectName("card");
        auto *v = new QVBoxLayout(f); v->setContentsMargins(16, 12, 16, 12); v->setSpacing(7);
        if (!title.isEmpty()) { auto *t = new QLabel(title); t->setObjectName("cardTitle"); v->addWidget(t); }
        body = v; return f;
    }
    QLabel *mkl(const QString &text, const QString &obj = "muted") {
        auto *l = new QLabel(text); l->setObjectName(obj); l->setWordWrap(true); return l;
    }
    QPushButton *mkbtn(const QString &text, const QString &obj = QString()) {
        auto *b = new QPushButton(text); if (!obj.isEmpty()) b->setObjectName(obj); return b;
    }
    QTableWidget *mktable(const QStringList &headers) {
        auto *t = new QTableWidget(0, headers.size());
        t->setHorizontalHeaderLabels(headers);
        t->verticalHeader()->setVisible(false);
        t->setEditTriggers(QAbstractItemView::NoEditTriggers);
        t->setSelectionBehavior(QAbstractItemView::SelectRows);
        t->setSelectionMode(QAbstractItemView::SingleSelection);
        t->setAlternatingRowColors(true);
        t->horizontalHeader()->setHighlightSections(false);
        t->horizontalHeader()->setStretchLastSection(true);
        return t;
    }
    QHBoxLayout *pathRow(QLineEdit *&edit, const QString &placeholder, const QString &btnText,
                         std::function<void()> onBrowse) {
        edit = new QLineEdit; edit->setPlaceholderText(placeholder);
        auto *b = mkbtn(btnText);
        connect(b, &QPushButton::clicked, this, [onBrowse] { onBrowse(); });
        auto *h = new QHBoxLayout; h->addWidget(edit, 1); h->addWidget(b); return h;
    }
    bool confirm(const QString &title, const QString &text) {
        if (selfTestMode) return true;
        return QMessageBox::question(this, title, text, QMessageBox::Yes | QMessageBox::No, QMessageBox::No) == QMessageBox::Yes;
    }

    void appendLog(const QString &s) {
        // 批量刷新：引擎一秒能吐上百行，逐行 append + toPlainText() 会把 UI 拖死
        logPending << s;
        if (!logFlushTimer) {
            logFlushTimer = new QTimer(this);
            logFlushTimer->setSingleShot(true);
            connect(logFlushTimer, &QTimer::timeout, this, [this] { flushLogs(); });
        }
        if (!logFlushTimer->isActive()) logFlushTimer->start(30);
    }
    void flushLogs() {
        if (logPending.isEmpty()) return;
        const QString t = logPending.join('\n');
        logPending.clear();
        if (logBox) logBox->appendPlainText(t);
        if (logView) logView->appendPlainText(t);
        logChars += t.size() + 1;
        if (logCountLab) logCountLab->setText(QString("共 %1 字符").arg(logChars));
    }
    void note(const QString &s) {
        if (statusLab) statusLab->setText(s);
        showToast(s);
    }

    void setBg(Bg b) {
        bgState = b;
        if (!stateChip) return;
        if (b == Bg::Connected) { stateChip->setObjectName("chipOn"); stateChip->setText("● 已连接 · MT6991"); }
        else if (b == Bg::Connecting) { stateChip->setObjectName("chip"); stateChip->setText("◌ 连接中…"); }
        else if (b == Bg::Busy) { stateChip->setObjectName("chip"); stateChip->setText("◌ 操作中…"); }
        else if (b == Bg::Error) { stateChip->setObjectName("chipWarn"); stateChip->setText("● 出错"); }
        else { stateChip->setObjectName("chip"); stateChip->setText("● 未连接"); }
        stateChip->style()->unpolish(stateChip); stateChip->style()->polish(stateChip);
        if (stateRing) stateRing->setMode(b == Bg::Connected ? 2 : (b == Bg::Connecting || b == Bg::Busy ? 1 : (b == Bg::Error ? 3 : 0)));
        updateBgTargets();
        bgDirty = true;
        update();
    }

    void applyTheme(bool light) {
        lightTheme = light;
        setStyleSheet(light ? kQssLight : kQssDark);
        updateBgTargets();
        bgDirty = true;
        if (ringGauge) ringGauge->setLight(light);
        if (fxOverlay) fxOverlay->update();
        update();
    }

    void bgTargetsFor(QColor &a, QColor &b, QColor &glow) const {
        if (lightTheme) {
            a = QColor("#eef4fb"); b = QColor("#d8e6f7"); glow = QColor(120, 180, 255, 70);
            return;
        }
        switch (bgState) {
            case Bg::Connecting: a = QColor("#081a2e"); b = QColor("#0c2438"); glow = QColor(94, 234, 212, 35); break;
            case Bg::Connected:  a = QColor("#071a1c"); b = QColor("#0b2338"); glow = QColor(94, 234, 212, 52); break;
            case Bg::Busy:       a = QColor("#101426"); b = QColor("#1a1236"); glow = QColor(167, 139, 250, 48); break;
            case Bg::Error:      a = QColor("#1b0d15"); b = QColor("#120b18"); glow = QColor(251, 113, 133, 48); break;
            default:             a = QColor("#060b18"); b = QColor("#0a1630"); glow = QColor(124, 196, 255, 42); break;
        }
    }
    void updateBgTargets() { bgTargetsFor(tgtA, tgtB, tgtGlow); }
    void onAnimTick();
    void showToast(const QString &s);

    // ================================================================== build
    void build();
    void buildConnectPage();
    void buildPartitionPage();
    void buildBackupPage();
    void buildFlashPage();
    void buildGptPage();
    void buildSuperPage();
    void buildPayloadPage();
    void buildLkPage();
    void buildToolsPage();
    void buildCatalogPage();
    void buildLogPage();
    void buildSettingsPage();

    // =================================================================== wire
    void wire();
    void navGo(int i, QPushButton *b);
    void fadePageIn();
    void applyNav(int i);
    void revealPage(int i);
    void openDetail(int idx);
    void trackFlashLog(const QString &s);
    void toggleTheme();
    void doSelfCheck(bool announce);
    void loadOptions();
    void doScan();
    void doConnect();
    void doDisconnect();

    // partitions
    void fillPartTable();
    void loadPartitions();
    void doPartRead();
    void doPartWrite();
    void doPartErase();

    // backup
    void fillBackupTable();
    void setBkChecks(int mode);
    QStringList bkSelected();
    void doBackup();
    void doVerify();
    void doRestore();

    // flash
    void doFlashPlan();
    void doFlash();

    // GPT
    void gptSetOut(const QString &s);
    void doGptVerifyCurrent();
    void doGptVerifyDir();
    void doGptBackup();
    void doGptRestore();
    void doGptRebuild();

    // super
    void doSuperInfo();
    void doSuperExtract();
    void doSuperPack();

    // payload
    void doPayloadInfo();
    void doPayloadExtract();

    // LK
    void doLkAnalyze();
    void doLkPatch();

    // tools
    void runToolCmd(const QString &label, const QStringList &argv, bool danger = false, const QString &dangerText = QString());
    void doRestart(const QString &target, const QString &label);
    void doFastboot(const QString &action);

    // catalog
    void loadCatalog();
    void fillCatalog();
    void showCatDetail(int idx);

    // log
    void copyLogs();
    void exportLogs();
    void clearLogs();

    // settings
    void saveSetting(const QString &key, const QJsonValue &val);
    void loadSettings();

    // selftest
    struct UIStep {
        QString name;
        std::function<void()> act;
        std::function<bool()> done;
    };
    void waitFor(std::function<bool()> pred, std::function<void()> then, const QString &what, int tries = 0);
    void selfTestRun();
    void selfTestDeep();
    void runUiSteps(const QList<UIStep> &steps, int idx, std::function<void()> finish);
    void selfTestShots(int i);
    void finishSelfTest();

    QStringList pageSubs = {
        "多 MTK · Preloader / BROM+exploit · DA / Auth / Preloader 自动探测 · 91 SoC",
        "97 个分区 · 4096 B 扇区 · A/B 槽 · 搜索 + 单分区 读 / 写 / 擦",
        "18 关键 · 96 全量 · manifest SHA256 · 恢复前强校验",
        "系统包 · 所选分区 · scatter · payload · 自定义地址",
        "主 GPT / 备份 GPT · CRC32 · scatter 重建",
        "super.img ←→ 逻辑分区镜像 · super_def.json 合成",
        "payload.bin / OTA ZIP → 各分区 .img",
        "改 lk.img 的指令语义 · 刷前先清数据",
        "常用操作 · 重启目标 · vbmeta / seccfg / RPMB · DA 高级",
        "95 条功能 / 术语 / 错误码手册",
        "本次会话 · 实时日志",
        "连接 · 主题 · 运行环境",
    };
};

// ======================================================================= build
void MainWindow::build()
{
    navNames = {"连接", "分区", "备份", "刷入", "GPT", "super", "解包", "LK", "工具", "大全", "日志", "设置"};
    criticalParts = {"nvram", "nvdata", "nvcfg", "persist", "sec1", "proinfo", "protect1", "protect2",
                     "seccfg", "ocdt", "md_sec", "otp", "frp", "misc", "boot_para", "dram_para",
                     "cdt_engineering_a", "cdt_engineering_b"};
    for (int k = 0; k < 54; ++k) {
        QRandomGenerator *rg = QRandomGenerator::global();
        fxParts.append(FXPart{rg->generateDouble(), rg->generateDouble(),
                              rg->generateDouble() * 6.2831853, 0.25 + rg->generateDouble() * 0.55});
    }

    auto *root = new QVBoxLayout(this); root->setContentsMargins(22, 14, 22, 10); root->setSpacing(8);

    auto *top = new QHBoxLayout;
    auto *brand = new QLabel("M  DeepLoader"); brand->setObjectName("brand"); top->addWidget(brand);
    auto *bs = new QLabel("MTK9400 Pro · Next"); bs->setObjectName("brandSub"); top->addWidget(bs);
    top->addStretch();
    stateChip = new QLabel("● 未连接"); stateChip->setObjectName("chip"); top->addWidget(stateChip);
    auto *themeBtn = new QPushButton(QString::fromUtf8("◐"));
    themeBtn->setObjectName("icbtn");
    themeBtn->setFixedSize(34, 34);
    themeBtn->setToolTip(QString::fromUtf8("切换主题（深色 / 浅色）"));
    connect(themeBtn, &QPushButton::clicked, this, [this] { toggleTheme(); });
    top->addWidget(themeBtn);
    root->addLayout(top);

    auto *nav = new QHBoxLayout; nav->setSpacing(2);
    for (int i = 0; i < navNames.size(); ++i) {
        auto *b = new QPushButton(navNames[i]); b->setCheckable(true); b->setProperty("nav", true);
        navBtns << b;
        nav->addWidget(b);
        connect(b, &QPushButton::clicked, this, [this, i, b] { navGo(i, b); });
    }
    root->addLayout(nav);

    statusLab = new QLabel("就绪 · 依赖自检中…"); statusLab->setObjectName("status");
    root->addWidget(statusLab);

    stack = new QStackedWidget;
    buildConnectPage();
    buildPartitionPage();
    buildBackupPage();
    buildFlashPage();
    buildGptPage();
    buildSuperPage();
    buildPayloadPage();
    buildLkPage();
    buildToolsPage();
    buildCatalogPage();
    buildLogPage();
    buildSettingsPage();
    root->addWidget(stack, 1);
    navBtns[0]->setChecked(true);

    // ---- 动画：翻页 reveal（fade + 14px 上滑）· toast · 状态环
    // 注意：QGraphicsOpacityEffect 只在翻页那 ~300ms 临时挂到 stack 上，动画结束立刻摘掉；
    // 常驻 effect 会让 stack 的每次重绘都走离屏 pixmap（输入/日志都卡）。
    slideAnim = new QPropertyAnimation(stack->layout(), "contentsMargins", this);
    slideAnim->setDuration(300);
    slideAnim->setEasingCurve(QEasingCurve::OutCubic);

    toastLab = new QLabel(this);
    toastLab->setObjectName("toast");
    toastLab->setAlignment(Qt::AlignCenter);
    toastLab->setAttribute(Qt::WA_TransparentForMouseEvents, true);
    toastFx = new QGraphicsOpacityEffect(toastLab);
    toastFx->setOpacity(1.0);
    toastLab->setGraphicsEffect(toastFx);
    toastLab->hide();
    toastAnim = new QPropertyAnimation(toastFx, "opacity", this);
    toastAnim->setDuration(360);
    connect(toastAnim, &QPropertyAnimation::finished, this, [this] {
        if (toastFx && toastFx->opacity() < 0.05 && toastLab) toastLab->hide();
    });
    toastTimer = new QTimer(this);
    toastTimer->setSingleShot(true);
    connect(toastTimer, &QTimer::timeout, this, [this] {
        if (!toastAnim) return;
        toastAnim->stop(); toastAnim->setStartValue(toastFx->opacity()); toastAnim->setEndValue(0.0); toastAnim->start();
    });

    // 指针透镜覆盖层（最上层）+ 所有按钮的点击波纹
    fxOverlay = new FxOverlay(this);
    fxOverlay->setGeometry(rect());
    fxOverlay->raise();
    for (auto *b : findChildren<QPushButton *>()) b->installEventFilter(this);
}

void MainWindow::buildConnectPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(0));

    auto *cols = new QHBoxLayout; cols->setSpacing(12);
    QVBoxLayout *leftBody = nullptr;
    auto *left = card("连接设置", leftBody);
    left->setMinimumWidth(380);
    modeBox = new QComboBox; viaBox = new QComboBox; portBox = new QComboBox;
    daBox = new QComboBox; authBox = new QComboBox; preBox = new QComboBox;
    auto row = [](const QString &label, QWidget *w) {
        auto *h = new QHBoxLayout; auto *l = new QLabel(label); l->setObjectName("muted"); l->setFixedWidth(84);
        h->addWidget(l); h->addWidget(w, 1); return h;
    };
    leftBody->addLayout(row("连接模式", modeBox));
    leftBody->addLayout(row("引导方式", viaBox));
    leftBody->addLayout(row("端口", portBox));
    leftBody->addLayout(row("DA loader", daBox));
    leftBody->addLayout(row("Auth", authBox));
    leftBody->addLayout(row("Preloader", preBox));
    auto *btns = new QHBoxLayout;
    scanBtn = mkbtn("扫描端口"); connectBtn = mkbtn("连接设备", "primary"); disconnectBtn = mkbtn("断开");
    disconnectBtn->setEnabled(false);
    btns->addWidget(scanBtn); btns->addWidget(connectBtn); btns->addWidget(disconnectBtn);
    leftBody->addLayout(btns);
    leftBody->addWidget(mkl("MT6991（天玑 9400）默认 C17（跳过 0xE1）；C16 若卡在 MEID 会自动回退 C17。其它 MTK 走通用 Preloader / BROM+exploit。", "muted"));
    cols->addWidget(left, 5);

    QVBoxLayout *rightBody = nullptr;
    auto *right = card("依赖自检", rightBody);
    checksLab = mkl("未检查", "muted");
    rightBody->addWidget(checksLab);
    auto *stl = new QLabel("连接状态"); stl->setObjectName("cardTitle"); rightBody->addWidget(stl);
    stateLab = mkl("未连接 · 自检通过后点「连接设备」", "muted");
    stateRing = new StateRing;
    auto *stRow = new QHBoxLayout;
    stRow->addWidget(stateLab, 1);
    stRow->addWidget(stateRing);
    rightBody->addLayout(stRow);
    rightBody->addStretch();
    cols->addWidget(right, 4);
    v->addLayout(cols, 1);

    logBox = new QPlainTextEdit; logBox->setReadOnly(true); logBox->setMaximumBlockCount(800);
    v->addWidget(logBox, 1);

    auto *cmdRow = new QHBoxLayout;
    cmdEdit = new QLineEdit;
    cmdEdit->setPlaceholderText("mtkclient 参数（白名单）: printgpt / r boot_a D:\\b.bin / da vbmeta 1 / ro 0x0 0x10000 out.bin");
    cmdRunBtn = mkbtn("执行", "primary");
    cmdRow->addWidget(cmdEdit, 1); cmdRow->addWidget(cmdRunBtn);
    v->addLayout(cmdRow);
    connect(cmdRunBtn, &QPushButton::clicked, this, [this] {
        QString s = cmdEdit->text().trimmed(); if (s.isEmpty()) return;
        if (!connected) { note("请先连接设备"); return; }
        QJsonObject pr; pr["argv"] = QJsonArray::fromStringList(s.split(' ', Qt::SkipEmptyParts));
        appendLog("[cmd] " + s);
        rpc->call("cmd", pr, [this](const QJsonObject &o) {
            auto r = o.value("result").toObject();
            if (!o.value("ok").toBool()) { appendLog("[cmd] " + o.value("error").toString()); return; }
            appendLog(QString("[cmd] rc=%1\n").arg(r.value("rc").toInt()) + r.value("text").toString().right(60000));
            note(r.value("ok").toBool() ? "命令完成" : "命令失败 rc=" + QString::number(r.value("rc").toInt()));
        });
    });

    stack->addWidget(pg);
}

void MainWindow::buildPartitionPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(1));

    auto *bar = new QHBoxLayout;
    partFilter = new QLineEdit; partFilter->setPlaceholderText("搜索分区名（如 boot / my_ / _a）…");
    partCountLab = mkl("未读取", "muted");
    auto *refresh = mkbtn("刷新 printgpt");
    bar->addWidget(partFilter, 1); bar->addWidget(partCountLab); bar->addWidget(refresh);
    v->addLayout(bar);

    partTable = mktable({"分区名", "偏移", "大小", "类型 / 槽"});
    partTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::Stretch);
    partTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
    partTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
    partTable->horizontalHeader()->setStretchLastSection(true);
    v->addWidget(partTable, 1);

    auto *ops = new QFrame; ops->setObjectName("card");
    auto *oh = new QHBoxLayout(ops); oh->setContentsMargins(12, 8, 12, 8); oh->setSpacing(6);
    partName = new QLineEdit; partName->setPlaceholderText("分区名"); partName->setFixedWidth(130);
    partPath = new QLineEdit; partPath->setPlaceholderText("文件路径（留空 → 读/写时弹窗选择）");
    auto *browse = mkbtn("浏览…");
    partReadBtn = mkbtn("读", "primary"); partWriteBtn = mkbtn("写"); partEraseBtn = mkbtn("擦", "danger");
    oh->addWidget(mkl("分区", "muted")); oh->addWidget(partName);
    oh->addWidget(partPath, 1); oh->addWidget(browse);
    oh->addWidget(partReadBtn); oh->addWidget(partWriteBtn); oh->addWidget(partEraseBtn);
    v->addWidget(ops);

    connect(partFilter, &QLineEdit::textChanged, this, [this] { fillPartTable(); });
    connect(refresh, &QPushButton::clicked, this, [this] { loadPartitions(); });
    connect(partTable, &QTableWidget::currentCellChanged, this, [this](int r, int, int, int) {
        if (r < 0) return;
        auto *it = partTable->item(r, 0);
        if (it) partName->setText(it->text());
    });
    connect(browse, &QPushButton::clicked, this, [this] {
        QString f = QFileDialog::getOpenFileName(this, "选择分区镜像文件", partPath->text());
        if (!f.isEmpty()) partPath->setText(f);
    });
    connect(partReadBtn, &QPushButton::clicked, this, [this] { doPartRead(); });
    connect(partWriteBtn, &QPushButton::clicked, this, [this] { doPartWrite(); });
    connect(partEraseBtn, &QPushButton::clicked, this, [this] { doPartErase(); });

    stack->addWidget(pg);
}

void MainWindow::buildBackupPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(2));

    auto *top = new QHBoxLayout;
    bkDir = new QLineEdit; bkDir->setPlaceholderText("备份目录（manifest.json 写在这里；建议空目录）");
    auto *browse = mkbtn("选择目录");
    top->addWidget(mkl("目录", "muted")); top->addWidget(bkDir, 1); top->addWidget(browse);
    v->addLayout(top);

    auto *sel = new QHBoxLayout;
    auto *bCrit = mkbtn("勾关键 18"); auto *bAll = mkbtn("勾全量"); auto *bNone = mkbtn("全不选");
    bkIncludeUserdata = new QCheckBox("包含 userdata（很大，慎勾）");
    sel->addWidget(bCrit); sel->addWidget(bAll); sel->addWidget(bNone);
    sel->addWidget(bkIncludeUserdata); sel->addStretch();
    sel->addWidget(mkl("manifest.json：name / file / size / sha256 / partSize / offset", "muted"));
    v->addLayout(sel);

    bkTable = mktable({"分区（勾选）", "大小", "类别"});
    bkTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::Stretch);
    bkTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
    bkTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
    v->addWidget(bkTable, 1);

    auto *btns = new QHBoxLayout;
    bkBackupBtn = mkbtn("备份勾选分区", "primary"); bkVerifyBtn = mkbtn("校验备份");
    bkRestoreBtn = mkbtn("恢复（强校验）", "danger");
    btns->addWidget(bkBackupBtn); btns->addWidget(bkVerifyBtn); btns->addWidget(bkRestoreBtn);
    btns->addStretch();
    btns->addWidget(mkl("恢复前：校验 sha256 / size / 分区容量；任一不符直接拒绝", "muted"));
    v->addLayout(btns);
    bkStatus = mkl("未开始 · 勾选分区后点「备份勾选分区」", "muted");
    v->addWidget(bkStatus);

    connect(browse, &QPushButton::clicked, this, [this] {
        QString d = QFileDialog::getExistingDirectory(this, "选择备份目录", bkDir->text());
        if (!d.isEmpty()) { bkDir->setText(d); saveSetting("backupDir", d); }
    });
    connect(bCrit, &QPushButton::clicked, this, [this] { setBkChecks(0); });
    connect(bAll, &QPushButton::clicked, this, [this] { setBkChecks(1); });
    connect(bNone, &QPushButton::clicked, this, [this] { setBkChecks(2); });
    connect(bkBackupBtn, &QPushButton::clicked, this, [this] { doBackup(); });
    connect(bkVerifyBtn, &QPushButton::clicked, this, [this] { doVerify(); });
    connect(bkRestoreBtn, &QPushButton::clicked, this, [this] { doRestore(); });

    stack->addWidget(pg);
}

void MainWindow::buildFlashPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(3));

    auto *top = new QHBoxLayout;
    flDir = new QLineEdit; flDir->setPlaceholderText("images 目录（含 boot.img / system.img / vendor.img …）");
    auto *browse = mkbtn("选择目录");
    flPlanBtn = mkbtn("生成计划", "primary"); flFlashBtn = mkbtn("开始刷入", "danger");
    top->addWidget(flDir, 1); top->addWidget(browse); top->addWidget(flPlanBtn); top->addWidget(flFlashBtn);
    v->addLayout(top);

    flInfo = mkl("选 images 目录 → 生成计划：GPT 分区按 A/B 双槽写；super 逻辑分区按 LP extent 绝对偏移 wo。", "muted");
    ringGauge = new RingGauge;
    {
        auto *gr = new QHBoxLayout;
        gr->addWidget(flInfo, 1);
        gr->addWidget(ringGauge, 0, Qt::AlignRight | Qt::AlignTop);
        v->addLayout(gr);
    }

    flTable = mktable({"写入", "镜像", "大小", "类型", "目标分区"});
    flTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::ResizeToContents);
    flTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::Stretch);
    flTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
    flTable->horizontalHeader()->setSectionResizeMode(3, QHeaderView::ResizeToContents);
    flTable->horizontalHeader()->setSectionResizeMode(4, QHeaderView::Stretch);
    v->addWidget(flTable, 1);

    connect(browse, &QPushButton::clicked, this, [this] {
        QString d = QFileDialog::getExistingDirectory(this, "选择系统包 images 目录", flDir->text());
        if (!d.isEmpty()) { flDir->setText(d); }
    });
    connect(flPlanBtn, &QPushButton::clicked, this, [this] { doFlashPlan(); });
    connect(flFlashBtn, &QPushButton::clicked, this, [this] { doFlash(); });

    stack->addWidget(pg);
}

void MainWindow::buildGptPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(4));

    auto *top = new QHBoxLayout;
    gptDir = new QLineEdit; gptDir->setPlaceholderText("GPT 备份目录（pgpt.bin / sgpt.bin / gpt.json）");
    auto *browse = mkbtn("选择目录");
    top->addWidget(mkl("目录", "muted")); top->addWidget(gptDir, 1); top->addWidget(browse);
    v->addLayout(top);

    auto *btns = new QHBoxLayout;
    gptVerifyBtn = mkbtn("校验当前 GPT", "primary");
    gptBackupBtn = mkbtn("备份 GPT → 此目录");
    gptVerifyDirBtn = mkbtn("校验备份目录");
    gptRestoreBtn = mkbtn("恢复 GPT ← 此目录", "danger");
    btns->addWidget(gptVerifyBtn); btns->addWidget(gptBackupBtn); btns->addWidget(gptVerifyDirBtn); btns->addWidget(gptRestoreBtn);
    btns->addStretch();
    v->addLayout(btns);

    auto *sc = new QHBoxLayout;
    gptScatter = new QLineEdit; gptScatter->setPlaceholderText("完整 scatter.txt（必须含 pgpt / sgpt 条目）");
    auto *sBrowse = mkbtn("选择 scatter");
    gptRebuildBtn = mkbtn("从 Scatter 重建 GPT（实验性）", "danger");
    sc->addWidget(mkl("Scatter", "muted")); sc->addWidget(gptScatter, 1); sc->addWidget(sBrowse); sc->addWidget(gptRebuildBtn);
    v->addLayout(sc);

    gptOut = new QPlainTextEdit; gptOut->setReadOnly(true); gptOut->setMaximumBlockCount(500);
    gptOut->setPlaceholderText("GPT 校验 / 备份 / 恢复 / 重建结果…");
    v->addWidget(gptOut, 1);

    connect(browse, &QPushButton::clicked, this, [this] {
        QString d = QFileDialog::getExistingDirectory(this, "选择 GPT 备份目录", gptDir->text());
        if (!d.isEmpty()) gptDir->setText(d);
    });
    connect(gptVerifyBtn, &QPushButton::clicked, this, [this] { doGptVerifyCurrent(); });
    connect(gptBackupBtn, &QPushButton::clicked, this, [this] { doGptBackup(); });
    connect(gptVerifyDirBtn, &QPushButton::clicked, this, [this] { doGptVerifyDir(); });
    connect(gptRestoreBtn, &QPushButton::clicked, this, [this] { doGptRestore(); });
    connect(sBrowse, &QPushButton::clicked, this, [this] {
        QString f = QFileDialog::getOpenFileName(this, "选择完整 scatter.txt", gptScatter->text(), "Scatter (*.txt);;所有文件 (*.*)");
        if (!f.isEmpty()) gptScatter->setText(f);
    });
    connect(gptRebuildBtn, &QPushButton::clicked, this, [this] { doGptRebuild(); });

    stack->addWidget(pg);
}

void MainWindow::buildSuperPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(5));

    auto *row1 = new QHBoxLayout;
    supImg = new QLineEdit; supImg->setPlaceholderText("super.img / super.bin");
    auto *b1 = mkbtn("浏览");
    supOut = new QLineEdit; supOut->setPlaceholderText("输出目录");
    auto *b2 = mkbtn("浏览");
    supInfoBtn = mkbtn("查看逻辑分区", "primary");
    supExtractBtn = mkbtn("解包 → 目录");
    row1->addWidget(mkl("super", "muted")); row1->addWidget(supImg, 1); row1->addWidget(b1);
    row1->addWidget(mkl("输出", "muted")); row1->addWidget(supOut, 1); row1->addWidget(b2);
    row1->addWidget(supInfoBtn); row1->addWidget(supExtractBtn);
    v->addLayout(row1);

    auto *row2 = new QHBoxLayout;
    supDef = new QLineEdit; supDef->setPlaceholderText("super_def.json 或固件目录");
    auto *b3 = mkbtn("浏览");
    supFullota = new QLineEdit; supFullota->setPlaceholderText("FULL_OTA 目录（可选）");
    auto *b4 = mkbtn("浏览");
    supPackBtn = mkbtn("合成 super.img", "primary");
    row2->addWidget(mkl("布局", "muted")); row2->addWidget(supDef, 1); row2->addWidget(b3);
    row2->addWidget(mkl("FULL_OTA", "muted")); row2->addWidget(supFullota, 1); row2->addWidget(b4);
    row2->addWidget(supPackBtn);
    v->addLayout(row2);

    supTable = mktable({"逻辑分区", "大小", "组"});
    supTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::Stretch);
    supTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
    supTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
    v->addWidget(supTable, 1);
    supStatus = mkl("低层：LP metadata（0x1000 geometry / 0x3000 header / extent → 绝对扇区）。纯本地，不碰设备。", "muted");
    v->addWidget(supStatus);

    connect(b1, &QPushButton::clicked, this, [this] {
        QString f = QFileDialog::getOpenFileName(this, "选择 super 镜像", supImg->text(), "super 镜像 (super*);;所有文件 (*.*)");
        if (!f.isEmpty()) supImg->setText(f);
    });
    connect(b2, &QPushButton::clicked, this, [this] {
        QString d = QFileDialog::getExistingDirectory(this, "选择输出目录", supOut->text());
        if (!d.isEmpty()) supOut->setText(d);
    });
    connect(b3, &QPushButton::clicked, this, [this] {
        QString f = QFileDialog::getOpenFileName(this, "选择 super_def.json（或固件目录里的任意文件）", supDef->text(), "super_def.json (*.json);;所有文件 (*.*)");
        if (!f.isEmpty()) supDef->setText(f);
    });
    connect(b4, &QPushButton::clicked, this, [this] {
        QString d = QFileDialog::getExistingDirectory(this, "选择 FULL_OTA 目录", supFullota->text());
        if (!d.isEmpty()) supFullota->setText(d);
    });
    connect(supInfoBtn, &QPushButton::clicked, this, [this] { doSuperInfo(); });
    connect(supExtractBtn, &QPushButton::clicked, this, [this] { doSuperExtract(); });
    connect(supPackBtn, &QPushButton::clicked, this, [this] { doSuperPack(); });

    stack->addWidget(pg);
}

void MainWindow::buildPayloadPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(6));

    auto *top = new QHBoxLayout;
    plPath = new QLineEdit; plPath->setPlaceholderText("payload.bin 或含 payload.bin 的 OTA ZIP");
    plInfoBtn = mkbtn("读取分区列表", "primary");
    top->addWidget(plPath, 1); top->addWidget(plInfoBtn);
    auto *b1 = mkbtn("浏览"); top->addWidget(b1);
    v->addLayout(top);

    auto *row = new QHBoxLayout;
    plOut = new QLineEdit; plOut->setPlaceholderText("解包输出目录");
    auto *b2 = mkbtn("选择目录");
    plExtractBtn = mkbtn("解包所选", "primary");
    auto *bAll = mkbtn("全选"); auto *bNone = mkbtn("全不选");
    row->addWidget(mkl("输出", "muted")); row->addWidget(plOut, 1); row->addWidget(b2);
    row->addWidget(bAll); row->addWidget(bNone); row->addWidget(plExtractBtn);
    v->addLayout(row);

    plTable = mktable({"解包", "分区", "大小"});
    plTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::ResizeToContents);
    plTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::Stretch);
    plTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
    v->addWidget(plTable, 1);
    plStatus = mkl("payload_dumper：读 manifest（partition / size / operation，含增量 ops）→ 按 block 解压出 .img。纯本地。", "muted");
    v->addWidget(plStatus);

    connect(b1, &QPushButton::clicked, this, [this] {
        QString f = QFileDialog::getOpenFileName(this, "选择 payload.bin / OTA ZIP", plPath->text(),
                                                 "payload / OTA (*.bin *.zip);;所有文件 (*.*)");
        if (!f.isEmpty()) plPath->setText(f);
    });
    connect(b2, &QPushButton::clicked, this, [this] {
        QString d = QFileDialog::getExistingDirectory(this, "选择解包输出目录", plOut->text());
        if (!d.isEmpty()) plOut->setText(d);
    });
    connect(plInfoBtn, &QPushButton::clicked, this, [this] { doPayloadInfo(); });
    connect(plExtractBtn, &QPushButton::clicked, this, [this] { doPayloadExtract(); });
    connect(bAll, &QPushButton::clicked, this, [this] {
        for (int r = 0; r < plTable->rowCount(); ++r) if (auto *it = plTable->item(r, 0)) it->setCheckState(Qt::Checked);
    });
    connect(bNone, &QPushButton::clicked, this, [this] {
        for (int r = 0; r < plTable->rowCount(); ++r) if (auto *it = plTable->item(r, 0)) it->setCheckState(Qt::Unchecked);
    });

    stack->addWidget(pg);
}

void MainWindow::buildLkPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(7));

    auto *row = new QHBoxLayout;
    lkPath = new QLineEdit; lkPath->setPlaceholderText("lk.img（或含 lk 分区的 MTK 容器镜像）");
    auto *b1 = mkbtn("浏览");
    lkOut = new QLineEdit; lkOut->setPlaceholderText("输出路径（留空 → 同名 _patched.img）");
    auto *b2 = mkbtn("另存为");
    row->addWidget(mkl("lk.img", "muted")); row->addWidget(lkPath, 1); row->addWidget(b1);
    row->addWidget(mkl("输出", "muted")); row->addWidget(lkOut, 1); row->addWidget(b2);
    v->addLayout(row);

    auto *cats = new QHBoxLayout;
    lkLock = new QCheckBox("伪装回锁（1）"); lkOrange = new QCheckBox("去黄字（2）"); lkWp = new QCheckBox("去写保护（8）");
    lkLock->setChecked(true); lkOrange->setChecked(true); lkWp->setChecked(true);
    lkAnalyzeBtn = mkbtn("分析（不写文件）", "primary");
    lkPatchBtn = mkbtn("修补 → 生成 lk_patched.img", "danger");
    cats->addWidget(mkl("修补类别", "muted")); cats->addWidget(lkLock); cats->addWidget(lkOrange); cats->addWidget(lkWp);
    cats->addStretch(); cats->addWidget(lkAnalyzeBtn); cats->addWidget(lkPatchBtn);
    v->addLayout(cats);

    lkTable = mktable({"修补项", "说明", "地址", "结果"});
    lkTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::ResizeToContents);
    lkTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::Stretch);
    lkTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
    lkTable->horizontalHeader()->setSectionResizeMode(3, QHeaderView::ResizeToContents);
    v->addWidget(lkTable, 1);

    lkStatus = mkl("按 AArch64 指令语义定位修补点（不依赖固件版本）。先「分析」看命中，再「修补」。", "muted");
    v->addWidget(lkStatus);
    lkLog = new QPlainTextEdit; lkLog->setReadOnly(true); lkLog->setMaximumBlockCount(200); lkLog->setMaximumHeight(110);
    lkLog->setPlaceholderText("lk_patch 输出…");
    v->addWidget(lkLog);
    v->addWidget(mkl("⚠ 刷前必须清数据：修补会改变 BL 锁定状态 → TEE 无法解密旧数据 → 不清 userdata 会卡解密。① 备份 ② 清 userdata（Recovery：清除数据） ③ 刷 lk_patched.img ④ 重启。", "warn"));

    connect(b1, &QPushButton::clicked, this, [this] {
        QString f = QFileDialog::getOpenFileName(this, "选择 lk.img", lkPath->text(), "镜像 (*.img *.bin);;所有文件 (*.*)");
        if (!f.isEmpty()) lkPath->setText(f);
    });
    connect(b2, &QPushButton::clicked, this, [this] {
        QString f = QFileDialog::getSaveFileName(this, "输出 lk_patched.img", lkOut->text().isEmpty() ? "lk_patched.img" : lkOut->text(), "镜像 (*.img);;所有文件 (*.*)");
        if (!f.isEmpty()) lkOut->setText(f);
    });
    connect(lkAnalyzeBtn, &QPushButton::clicked, this, [this] { doLkAnalyze(); });
    connect(lkPatchBtn, &QPushButton::clicked, this, [this] { doLkPatch(); });

    stack->addWidget(pg);
}

void MainWindow::buildToolsPage()
{
    auto *pg = new QWidget;
    auto *pv = new QVBoxLayout(pg); pv->setContentsMargins(0, 0, 0, 0); pv->setSpacing(8);
    pv->addWidget(pageHeader(8));

    auto *sa = new QScrollArea; sa->setWidgetResizable(true); sa->setFrameShape(QFrame::NoFrame);
    auto *inner = new QWidget; auto *v = new QVBoxLayout(inner); v->setContentsMargins(0, 0, 6, 0); v->setSpacing(10);
    sa->setWidget(inner);
    pv->addWidget(sa, 1);

    // restart targets
    {
        QVBoxLayout *b = nullptr; auto *c = card("重启目标（经 DA / BROM 的 meta 命令，不依赖 adb）", b);
        auto *g = new QGridLayout; g->setSpacing(6);
        struct R { const char *id; const char *label; };
        QList<R> rs = {{"system", "系统重启 (reset)"}, {"fastboot", "FASTBOOT"}, {"factfact", "FACTFACT"},
                       {"metameta", "METAMETA"}, {"factorym", "FACTORYM"}, {"advemeta", "ADVEMETA"},
                       {"at+nboot", "AT+NBOOT"}, {"meta2", "meta2 (wdt)"}};
        int i = 0;
        for (const auto &r : rs) {
            auto *btn = mkbtn(r.label);
            connect(btn, &QPushButton::clicked, this, [this, r] { doRestart(QString::fromLatin1(r.id), QString::fromUtf8(r.label)); });
            g->addWidget(btn, i / 4, i % 4); ++i;
        }
        b->addLayout(g);
        v->addWidget(c);
    }
    // diagnostics
    {
        QVBoxLayout *b = nullptr; auto *c = card("常用操作 · 只读诊断", b);
        auto *g = new QGridLayout; g->setSpacing(6);
        struct T { const char *label; QStringList argv; };
        QList<T> ts = {
            {"gettargetconfig（SBC / DAA / SLA）", {"gettargetconfig"}},
            {"logs（mtkclient 日志）", {"logs"}},
            {"footer", {"footer"}},
            {"dumpbrom", {"dumpbrom"}},
            {"dumppreloader", {"dumppreloader"}},
            {"crash preloader（实验性）", {"crash"}},
        };
        int i = 0;
        for (const auto &t : ts) {
            auto *btn = mkbtn(t.label);
            connect(btn, &QPushButton::clicked, this, [this, t] { runToolCmd(t.label, t.argv); });
            g->addWidget(btn, i / 3, i % 3); ++i;
        }
        b->addLayout(g);
        v->addWidget(c);
    }
    // vbmeta + seccfg
    {
        QVBoxLayout *b = nullptr; auto *c = card("Vbmeta 修补 · BL 解锁 / 上锁（会写设备）", b);
        auto *h = new QHBoxLayout;
        auto *vb = new QComboBox; vb->addItems({"0 · locked", "1 · disable_verity", "2 · disable_verification", "3 · disable verity+verification"});
        auto *vbBtn = mkbtn("da vbmeta 修补", "danger");
        connect(vbBtn, &QPushButton::clicked, this, [this, vb] {
            runToolCmd("vbmeta 修补 " + vb->currentText().left(1), {"da", "vbmeta", vb->currentText().left(1)}, true,
                       "将把 vbmeta 修补为模式 " + vb->currentText() + "（改 verity 标志）。确定？");
        });
        h->addWidget(mkl("vbmeta 模式", "muted")); h->addWidget(vb, 1); h->addWidget(vbBtn);
        auto *h2 = new QHBoxLayout;
        auto *bu = mkbtn("da seccfg unlock（解锁 BL）", "danger");
        auto *bl = mkbtn("da seccfg lock（回锁 BL）", "danger");
        connect(bu, &QPushButton::clicked, this, [this] {
            runToolCmd("BL 解锁", {"da", "seccfg", "unlock"}, true, "da seccfg unlock —— 改 seccfg 有变砖风险，确定？");
        });
        connect(bl, &QPushButton::clicked, this, [this] {
            runToolCmd("BL 上锁", {"da", "seccfg", "lock"}, true, "da seccfg lock —— 改 seccfg 有变砖风险，确定？");
        });
        h2->addWidget(bu); h2->addWidget(bl); h2->addStretch();
        b->addLayout(h); b->addLayout(h2);
        v->addWidget(c);
    }
    // RPMB
    {
        QVBoxLayout *b = nullptr; auto *c = card("RPMB 读 / 写 / 擦（安全存储，危险）", b);
        auto *h = new QHBoxLayout;
        auto *r = mkbtn("读取 RPMB → 文件"); auto *w = mkbtn("写入 RPMB ← 文件", "danger"); auto *e = mkbtn("擦除 RPMB", "danger");
        connect(r, &QPushButton::clicked, this, [this] {
            QString f = QFileDialog::getSaveFileName(this, "保存 RPMB 到文件", "rpmb.bin");
            if (!f.isEmpty()) runToolCmd("RPMB 读取", {"da", "rpmb", "r", f});
        });
        connect(w, &QPushButton::clicked, this, [this] {
            QString f = QFileDialog::getOpenFileName(this, "选择要写入 RPMB 的文件");
            if (!f.isEmpty()) runToolCmd("RPMB 写入", {"da", "rpmb", "w", f}, true, "写 RPMB（安全存储）确定？");
        });
        connect(e, &QPushButton::clicked, this, [this] {
            runToolCmd("RPMB 擦除", {"da", "rpmb", "e"}, true, "擦除 RPMB（安全存储）？不可恢复！");
        });
        h->addWidget(r); h->addWidget(w); h->addWidget(e); h->addStretch();
        b->addLayout(h); v->addWidget(c);
    }
    // preloader
    {
        QVBoxLayout *b = nullptr; auto *c = card("Preloader 读 / 写 / 擦（写错会变砖）", b);
        auto *h = new QHBoxLayout;
        auto *r = mkbtn("读取 preloader → 文件"); auto *w = mkbtn("写入 preloader ← 文件", "danger"); auto *e = mkbtn("擦除 preloader", "danger");
        connect(r, &QPushButton::clicked, this, [this] {
            QString f = QFileDialog::getSaveFileName(this, "保存 Preloader 到文件", "preloader.bin");
            if (!f.isEmpty()) runToolCmd("Preloader 读取", {"r", "preloader", f});
        });
        connect(w, &QPushButton::clicked, this, [this] {
            QString f = QFileDialog::getOpenFileName(this, "选择 Preloader 镜像");
            if (!f.isEmpty()) runToolCmd("Preloader 写入", {"w", "preloader", f}, true, "写 preloader 写错会变砖！确定？");
        });
        connect(e, &QPushButton::clicked, this, [this] {
            runToolCmd("Preloader 擦除", {"e", "preloader"}, true, "擦除 preloader 会变砖！确定？");
        });
        h->addWidget(r); h->addWidget(w); h->addWidget(e); h->addStretch();
        b->addLayout(h); v->addWidget(c);
    }
    // custom address
    {
        QVBoxLayout *b = nullptr; auto *c = card("自定义地址读写（ro / wo）", b);
        auto *h = new QHBoxLayout;
        auto *off = new QLineEdit("0x0"); off->setFixedWidth(120); off->setPlaceholderText("偏移 hex");
        auto *len = new QLineEdit("0x10000"); len->setFixedWidth(120); len->setPlaceholderText("长度 hex");
        auto *f = new QLineEdit; f->setPlaceholderText("文件路径");
        auto *bf = mkbtn("浏览");
        auto *br = mkbtn("ro 读"); auto *bw = mkbtn("wo 写", "danger");
        h->addWidget(mkl("偏移", "muted")); h->addWidget(off);
        h->addWidget(mkl("长度", "muted")); h->addWidget(len);
        h->addWidget(f, 1); h->addWidget(bf); h->addWidget(br); h->addWidget(bw);
        connect(bf, &QPushButton::clicked, this, [this, f] {
            QString p = QFileDialog::getOpenFileName(this, "选择文件", f->text());
            if (!p.isEmpty()) f->setText(p);
        });
        connect(br, &QPushButton::clicked, this, [this, off, len, f] {
            QString p = f->text().trimmed();
            if (p.isEmpty()) { p = QFileDialog::getSaveFileName(this, "保存到文件", "read.bin"); if (p.isEmpty()) return; f->setText(p); }
            runToolCmd("ro " + off->text(), {"ro", off->text().trimmed(), len->text().trimmed(), p});
        });
        connect(bw, &QPushButton::clicked, this, [this, off, len, f] {
            QString p = f->text().trimmed();
            if (p.isEmpty() || !QFile::exists(p)) { note("先选一个要写入的文件"); return; }
            runToolCmd("wo " + off->text(), {"wo", off->text().trimmed(), len->text().trimmed(), p}, true,
                       "按地址写 wo " + off->text() + " " + len->text() + "（最容易写错）—— 确定？");
        });
        b->addLayout(h); v->addWidget(c);
    }
    // fastboot + misc
    {
        QVBoxLayout *b = nullptr; auto *c = card("Fastboot · 其他", b);
        auto *h = new QHBoxLayout;
        auto *fd = mkbtn("fastboot devices"); auto *fr = mkbtn("fastboot reboot", "danger");
        auto *gc = mkbtn("da generatekeys（生成密钥）");
        connect(fd, &QPushButton::clicked, this, [this] { doFastboot("devices"); });
        connect(fr, &QPushButton::clicked, this, [this] { doFastboot("reboot"); });
        connect(gc, &QPushButton::clicked, this, [this] { runToolCmd("da generatekeys", {"da", "generatekeys"}); });
        h->addWidget(fd); h->addWidget(fr); h->addWidget(gc); h->addStretch();
        b->addLayout(h);
        b->addWidget(mkl("恢复出厂设置 / 清除数据：这台 DA 的 erase（e/es）实测会失败（xread: Wrong length）→ 请用 Recovery：关机 → 按住 电源键 + 音量下 约 5 秒 → 清除数据 → 格式化数据分区 → 输入验证码。", "warn"));
        v->addWidget(c);
    }
    v->addStretch();

    stack->addWidget(pg);
}

void MainWindow::buildCatalogPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(9));

    auto *bar = new QHBoxLayout;
    catSearch = new QLineEdit; catSearch->setPlaceholderText("搜索功能 / 术语 / 错误码（如 erase、错误码、vbmeta）…");
    catFilter = new QComboBox;
    catCountLab = mkl("", "muted");
    bar->addWidget(catSearch, 1); bar->addWidget(catFilter); bar->addWidget(catCountLab);
    v->addLayout(bar);

    auto *h = new QHBoxLayout; h->setSpacing(10);
    catList = new QListWidget; catList->setMinimumWidth(360);
    catDetail = new QTextBrowser;
    h->addWidget(catList, 4); h->addWidget(catDetail, 6);
    v->addLayout(h, 1);

    connect(catSearch, &QLineEdit::textChanged, this, [this] { fillCatalog(); });
    connect(catFilter, QOverload<int>::of(&QComboBox::currentIndexChanged), this, [this](int) { fillCatalog(); });
    connect(catList, &QListWidget::currentRowChanged, this, [this](int row) {
        if (row < 0) return;
        auto *it = catList->item(row);
        if (it) showCatDetail(it->data(Qt::UserRole).toInt());
    });
    stack->addWidget(pg);
}

void MainWindow::buildLogPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(10));

    auto *bar = new QHBoxLayout;
    auto *bCopy = mkbtn("复制全部"); auto *bExp = mkbtn("导出…"); auto *bClr = mkbtn("清空");
    logCountLab = mkl("共 0 字符", "muted");
    bar->addWidget(bCopy); bar->addWidget(bExp); bar->addWidget(bClr); bar->addStretch(); bar->addWidget(logCountLab);
    v->addLayout(bar);

    logView = new QPlainTextEdit; logView->setReadOnly(true); logView->setMaximumBlockCount(5000);
    v->addWidget(logView, 1);

    connect(bCopy, &QPushButton::clicked, this, [this] { copyLogs(); });
    connect(bExp, &QPushButton::clicked, this, [this] { exportLogs(); });
    connect(bClr, &QPushButton::clicked, this, [this] { clearLogs(); });
    stack->addWidget(pg);
}

void MainWindow::buildSettingsPage()
{
    auto *pg = new QWidget;
    auto *v = new QVBoxLayout(pg); v->setContentsMargins(0, 0, 0, 0); v->setSpacing(8);
    v->addWidget(pageHeader(11));

    QVBoxLayout *b1 = nullptr; auto *c1 = card("外观 · 主题", b1);
    auto *h = new QHBoxLayout;
    themeBox = new QComboBox; themeBox->addItem("深色 · 液态玻璃", "dark"); themeBox->addItem("浅色 · 液态玻璃", "light");
    h->addWidget(mkl("主题", "muted")); h->addWidget(themeBox); h->addStretch();
    b1->addLayout(h);
    b1->addWidget(mkl("深色：状态驱动背景（未连接 · 连接中 · 已连接 · 操作中 · 出错）。主题与备份目录写入 _data/settings.json。", "muted"));
    v->addWidget(c1);

    QVBoxLayout *b2 = nullptr; auto *c2 = card("依赖自检 · 运行环境", b2);
    settingsSelfCheckLab = mkl("未检查", "muted");
    b2->addWidget(settingsSelfCheckLab);
    envLab = mkl("", "muted");
    b2->addWidget(envLab);
    auto *btns = new QHBoxLayout;
    auto *re = mkbtn("重新运行自检", "primary");
    auto *openD = mkbtn("打开数据目录");
    btns->addWidget(re); btns->addWidget(openD); btns->addStretch();
    b2->addLayout(btns);
    v->addWidget(c2);

    QVBoxLayout *b3 = nullptr; auto *c3 = card("关于", b3);
    b3->addWidget(mkl("MTK DeepLoader Next · v15 · 12 页全接线 Qt 6 Widgets 界面 + JSON-RPC 后端。作者：Kazaf-DeepSeek harness。", "muted"));
    b3->addWidget(mkl("后端方法：selfcheck / options / scan / connect / disconnect / partitions / read / write / erase / backup / verify / restore / flash_plan / flash / gpt_backup / gpt_verify / gpt_restore / gpt_rebuild / super_info / super_extract / super_pack / payload_info / payload_extract / lk_analyze / lk_patch / restart / fastboot / catalog / settings_get / settings_set", "muted"));
    v->addWidget(c3);
    v->addStretch();

    connect(themeBox, QOverload<int>::of(&QComboBox::currentIndexChanged), this, [this](int) {
        bool light = themeBox->currentData().toString() == "light";
        applyTheme(light);
        saveSetting("theme", light ? "light" : "dark");
    });
    connect(re, &QPushButton::clicked, this, [this] { doSelfCheck(true); });
    connect(openD, &QPushButton::clicked, this, [this] {
        QString dataDir = QDir(QFileInfo(script).absolutePath()).filePath("../_data");
        QDir().mkpath(dataDir);
        QDesktopServices::openUrl(QUrl::fromLocalFile(QDir(dataDir).absolutePath()));
    });
    stack->addWidget(pg);
}

// ======================================================================== wire
void MainWindow::wire()
{
    selfTestDir = qEnvironmentVariable("MTKDL_UISELFTEST");
    selfTestMode = !selfTestDir.isEmpty();

    rpc = new Rpc(this);
    connect(rpc, &Rpc::logText, this, [this](const QString &s) { appendLog(s); trackFlashLog(s); });

    connect(connectBtn, &QPushButton::clicked, this, [this] { doConnect(); });
    connect(disconnectBtn, &QPushButton::clicked, this, [this] { doDisconnect(); });
    connect(scanBtn, &QPushButton::clicked, this, [this] { doScan(); });
    envLab->setText(QString("Python: %1\nbackend: %2\nroot: %3").arg(python, script,
        QDir::cleanPath(QDir(QFileInfo(script).absolutePath()).filePath(".."))));

    rpc->start(python, script);
    // 动画时钟：30fps 驱动背景光斑 / 状态环 / 呼吸 / 连接中的省略号
    animClock.start();
    animLastT = 0;
    animTimer = new QTimer(this);
    animTimer->setInterval(50);   // ~20fps：背景动效足够顺，同时把 CPU 压下来
    connect(animTimer, &QTimer::timeout, this, &MainWindow::onAnimTick);
    animTimer->start();
    QTimer::singleShot(12000, this, [this] {
        if (checksLab->text() == "未检查") {
            stateLab->setText("后端无响应 —— 请检查 Python 路径（mtkdl.ini / MTKDL_PYTHON）");
            note("✗ 后端无响应 —— 检查 Python 路径（mtkdl.ini 或 MTKDL_PYTHON）");
        }
    });
    QTimer::singleShot(350, this, [this] {
        loadSettings();
        doSelfCheck(false);
    });
}

void MainWindow::onAnimTick()
{
    if (!isVisible() || isMinimized()) return;   // 最小化/隐藏时不烧 CPU
    if (!isActiveWindow()) {                      // 不在前台（用户在看别的窗口）→ 动画几乎全停
        if ((++idleTick % 20) != 0) return;
    } else {
        idleTick = 0;
    }
    const qreal t = animClock.elapsed() / 1000.0;
    qreal dt = t - animLastT;
    if (dt <= 0 || dt > 0.5) dt = 0.033;
    animLastT = t;
    ++bgTick;
    if ((bgTick % 8) == 0) bgDirty = true;   // orbs 层 ~3fps 重画就够（drift 周期 18-26s）；粒子仍 24fps
    const qreal k = 1.0 - std::exp(-dt * 4.2);       // 状态色平滑过渡（约 0.7s）
    curA = lerpColor(curA, tgtA, k);
    curB = lerpColor(curB, tgtB, k);
    curGlow = lerpColor(curGlow, tgtGlow, k);
    {
        auto snapNear = [](QColor &c, const QColor &tg) {
            if (qAbs(c.red() - tg.red()) <= 1 && qAbs(c.green() - tg.green()) <= 1
                && qAbs(c.blue() - tg.blue()) <= 1 && qAbs(c.alpha() - tg.alpha()) <= 1) c = tg;
        };
        snapNear(curA, tgtA); snapNear(curB, tgtB); snapNear(curGlow, tgtGlow);
    }
    if (stateRing) stateRing->tick(t, dt);
    // 指针：光斑 / 透镜 lerp / orb 视差（HTML pointermove + inkLens + parallax）
    const QPoint lp = mapFromGlobal(QCursor::pos());
    const bool inside = rect().contains(lp);
    pointerPos = QPointF(lp);
    const qreal nxp = qBound<qreal>(-0.5, qreal(lp.x()) / qMax(1, width()) - 0.5, 0.5);
    const qreal nyp = qBound<qreal>(-0.5, qreal(lp.y()) / qMax(1, height()) - 0.5, 0.5);
    orbParX += (nxp - orbParX) * (1 - std::exp(-dt * 8.0));
    orbParY += (nyp - orbParY) * (1 - std::exp(-dt * 8.0));
    const qreal lk = 1 - std::exp(-dt * 11.0);
    lensPos.setX(lensPos.x() + (lp.x() - lensPos.x()) * lk);
    lensPos.setY(lensPos.y() + (lp.y() - lensPos.y()) * lk);
    if (fxOverlay) fxOverlay->setLens(lensPos, inside, lightTheme);
    // 粒子漂移（速度跟状态：connecting 2.0 / busy 1.4 / connected 0.7 / error 0.25 / idle 0.5）
    const qreal spd = bgState == Bg::Connecting ? 2.0 : bgState == Bg::Busy ? 1.4
                     : bgState == Bg::Error ? 0.25 : bgState == Bg::Connected ? 0.7 : 0.5;
    const qreal step = qMin(dt, 0.05) * 60.0;
    QRandomGenerator *rng = QRandomGenerator::global();
    for (FXPart &q : fxParts) {
        q.a += (rng->generateDouble() - 0.5) * 0.035 * spd * step;
        q.x += std::cos(q.a) * q.sp * spd * 0.0007 * step;
        q.y += std::sin(q.a) * q.sp * spd * 0.0007 * step;
        if (q.x < 0) q.x += 1; if (q.x > 1) q.x -= 1;
        if (q.y < 0) q.y += 1; if (q.y > 1) q.y -= 1;
    }
    // dock 滑光：向 active 按钮 geometry 插值
    if (navBtns.size() > navActive && navBtns[navActive]) {
        const QRectF tr = navBtns[navActive]->geometry();
        if (!dockGlowInit) { dockGlow = tr; dockGlowInit = true; }
        else {
            const qreal dk = 1 - std::exp(-dt * 7.5);
            dockGlow.setX(dockGlow.x() + (tr.x() - dockGlow.x()) * dk);
            dockGlow.setY(dockGlow.y() + (tr.y() - dockGlow.y()) * dk);
            dockGlow.setWidth(dockGlow.width() + (tr.width() - dockGlow.width()) * dk);
            dockGlow.setHeight(dockGlow.height() + (tr.height() - dockGlow.height()) * dk);
        }
    }
    if (ringGauge) ringGauge->tick(dt);
    if (stateChip && (bgState == Bg::Connecting || bgState == Bg::Busy)) {
        const int dots = int(t * 3.0) % 3 + 1;
        const QString base = bgState == Bg::Connecting ? QString::fromUtf8("◌ 连接中") : QString::fromUtf8("◌ 操作中");
        const QString txt = base + QString(dots, '.');
        if (stateChip->text() != txt) stateChip->setText(txt);
    }
    update();
}

void MainWindow::showToast(const QString &s)
{
    if (!toastLab || s.isEmpty()) return;
    QString t = s.simplified();
    if (t.size() > 110) t = t.left(108) + QString::fromUtf8("…");
    toastLab->setText(t);
    toastLab->adjustSize();
    toastLab->move((width() - toastLab->width()) / 2, height() - toastLab->height() - 46);
    toastLab->show();
    toastLab->raise();
    if (toastAnim) toastAnim->stop();
    if (toastFx) toastFx->setOpacity(1.0);
    if (toastTimer) toastTimer->start(2400);
}

void MainWindow::navGo(int i, QPushButton *b)
{
    if (!stack || i < 0 || i >= stack->count()) return;
    if (navSwitching) return;
    const bool same = (stack->currentIndex() == i);
    for (auto *w : navBtns) w->setChecked(w == b);
    navActive = i;
    // 响应优先：点 tab 立刻切页（applyNav → 新页 240ms 淡入），不再先等旧页淡出
    Q_UNUSED(same);
    applyNav(i);
}

void MainWindow::applyNav(int i)
{
    stack->setCurrentIndex(i);
    fadePageIn();
    if (slideAnim) {
        slideAnim->stop();
        slideAnim->setStartValue(QVariant::fromValue(QMargins(0, 14, 0, 0)));
        slideAnim->setEndValue(QVariant::fromValue(QMargins(0, 0, 0, 0)));
        slideAnim->start();
    }
    // 注：逐块 QGraphicsOpacityEffect 与 stack 级 opacity effect 嵌套会破坏表格/卡片渲染
    // （实测只渲染出一部分块），所以只保留 stack 级 reveal（fade + 14px 上滑）。
    // 其余 HTML 交互动效（粒子/光斑/透镜/dock 滑光/详细弹窗/波纹/进度环）照常工作。
    if (i == 1) loadPartitions();
    else if (i == 2) {
        if (partArr.isEmpty() && connected) loadPartitions();
        fillBackupTable();
    }
    else if (i == 9) loadCatalog();
}

// 新页淡入 300ms；结束立刻 setGraphicsEffect(nullptr) 摘掉 effect（避免常驻离屏渲染）
void MainWindow::fadePageIn()
{
    if (pageAnim) { pageAnim->disconnect(this); pageAnim->stop(); pageAnim = nullptr; }
    if (pageFx) { stack->setGraphicsEffect(nullptr); pageFx = nullptr; }
    pageFx = new QGraphicsOpacityEffect(stack);
    pageFx->setOpacity(0.0);
    stack->setGraphicsEffect(pageFx);
    auto *an = new QPropertyAnimation(pageFx, "opacity", this);
    an->setDuration(240);
    an->setStartValue(0.0);
    an->setEndValue(1.0);
    an->setEasingCurve(QEasingCurve::OutCubic);
    connect(an, &QPropertyAnimation::finished, this, [this] {
        if (pageFx) { stack->setGraphicsEffect(nullptr); pageFx = nullptr; }
        pageAnim = nullptr;
    });
    pageAnim = an;
    an->start();
}

// HTML .rv 的逐块上浮：每个直接子块 opacity 0→1（延迟 i*45ms，420ms OutCubic）
void MainWindow::revealPage(int i)
{
    for (auto *a : revealAnims) { if (a) { a->stop(); a->deleteLater(); } }
    revealAnims.clear();
    for (auto *fx : revealFx) { if (fx) fx->setOpacity(1.0); }
    revealFx.clear();
    QWidget *pg = stack ? stack->widget(i) : nullptr;
    if (!pg) return;
    const QList<QWidget *> blocks = pg->findChildren<QWidget *>(QString(), Qt::FindDirectChildrenOnly);
    int bi = 0;
    for (QWidget *w : blocks) {
        if (w->width() < 4 || w->height() < 4) continue;
        auto *fx = new QGraphicsOpacityEffect(w);
        fx->setOpacity(0.0);
        w->setGraphicsEffect(fx);
        auto *an = new QPropertyAnimation(fx, "opacity", this);
        an->setDuration(420);
        an->setStartValue(0.0);
        an->setEndValue(1.0);
        an->setEasingCurve(QEasingCurve::OutCubic);
        QTimer::singleShot(qMin(bi, 8) * 45, an, [an] { an->start(); });
        revealFx << fx;
        revealAnims << an;
        ++bi;
    }
}

void MainWindow::keyPressEvent(QKeyEvent *e)
{
    if (e->key() >= Qt::Key_1 && e->key() <= Qt::Key_9
        && !(e->modifiers() & (Qt::ControlModifier | Qt::AltModifier | Qt::MetaModifier))) {
        const int n = e->key() - Qt::Key_1;
        if (n < navBtns.size()) navGo(n, navBtns[n]);
        return;
    }
    QWidget::keyPressEvent(e);
}

bool MainWindow::eventFilter(QObject *o, QEvent *e)
{
    if (e->type() == QEvent::MouseButtonPress) {
        auto *b = qobject_cast<QPushButton *>(o);
        if (b && b->isEnabled()) {
            auto *me = static_cast<QMouseEvent *>(e);
            if (me->button() == Qt::LeftButton) new Ripple(b, me->position());
        }
    }
    return QWidget::eventFilter(o, e);
}

void MainWindow::toggleTheme()
{
    if (!themeBox) return;
    themeBox->setCurrentIndex(themeBox->currentIndex() == 0 ? 1 : 0);
}

void MainWindow::trackFlashLog(const QString &s)
{
    if (!ringGauge) return;
    static const QRegularExpression re(QStringLiteral("^\\[flash\\] (\\d+)/(\\d+) (.*)$"));
    const auto m = re.match(s);
    if (m.hasMatch()) {
        const int i = m.captured(1).toInt(), n = m.captured(2).toInt();
        if (n > 0) ringGauge->setValue(qreal(i - 1) / n);
        ringGauge->setActive(true);
        ringGauge->setCaption(QString::fromUtf8("正在写入 · ") + m.captured(3));
    } else if (s.startsWith(QString::fromUtf8("[flash] ✓"))) {
        ringGauge->setCaption(QString::fromUtf8("写入完成 · ") + s.mid(9).trimmed());
    } else if (s.startsWith(QString::fromUtf8("[flash] ✗"))) {
        ringGauge->setCaption(QString::fromUtf8("写入失败 · ") + s.mid(9).trimmed());
    }
}

// 页头「详细」→ v15 HTML 的 DETAILS（液态展开：从触发按钮的 rect 放大到居中卡片）
void MainWindow::openDetail(int idx)
{
    static const char *titles[9] = {"详细 · 连接", "详细 · 分区表", "详细 · 备份与恢复", "详细 · 刷入分区",
                                    "详细 · GPT 分区表", "详细 · super 重组", "详细 · payload 解包",
                                    "详细 · LK 修补", "详细 · 工具"};
    static const char *htmls[9] = {kDetail_connect, kDetail_parts, kDetail_backup, kDetail_flash, kDetail_gpt,
                                   kDetail_super, kDetail_payload, kDetail_lk, kDetail_tools};
    if (idx < 0 || idx > 8) return;
    auto *dlg = new QDialog(this, Qt::Dialog | Qt::FramelessWindowHint);
    dlg->setAttribute(Qt::WA_TranslucentBackground, true);
    dlg->setAttribute(Qt::WA_DeleteOnClose, true);
    dlg->setModal(true);
    auto *outer = new QVBoxLayout(dlg);
    outer->setContentsMargins(22, 22, 22, 22);
    auto *card = new QFrame;
    card->setObjectName("detailCard");
    outer->addWidget(card);
    auto *v = new QVBoxLayout(card);
    v->setContentsMargins(24, 16, 24, 16);
    v->setSpacing(10);
    auto *head = new QHBoxLayout;
    auto *tt = new QLabel(QString::fromUtf8(titles[idx]));
    tt->setObjectName("cardTitle");
    tt->setStyleSheet("font-size:16px;");
    auto *x = new QPushButton(QString::fromUtf8("✕"));
    x->setObjectName("detailClose");
    x->setFixedSize(30, 30);
    head->addWidget(tt, 1);
    head->addWidget(x);
    v->addLayout(head);
    auto *br = new QTextBrowser;
    br->setObjectName("detailText");
    br->setHtml(QString::fromUtf8(htmls[idx]));
    br->setOpenExternalLinks(false);
    v->addWidget(br, 1);
    auto *foot = new QHBoxLayout;
    foot->addStretch();
    auto *ok = new QPushButton(QString::fromUtf8("关闭"));
    ok->setObjectName("primary");
    foot->addWidget(ok);
    v->addLayout(foot);
    connect(x, &QPushButton::clicked, dlg, &QDialog::accept);
    connect(ok, &QPushButton::clicked, dlg, &QDialog::accept);
    const QString extra = lightTheme
        ? QStringLiteral("\nQFrame#detailCard { background: rgba(255,255,255,250); border: 1px solid rgba(60,100,170,95); border-radius: 20px; }")
        : QStringLiteral("\nQFrame#detailCard { background: rgba(18,28,52,250); border: 1px solid rgba(140,180,255,120); border-radius: 20px; }");
    dlg->setStyleSheet((lightTheme ? kQssLight : kQssDark) + extra);
    const QSize sz(780, 580);
    QRect target(mapToGlobal(QPoint(width() / 2 - sz.width() / 2, height() / 2 - sz.height() / 2)), sz);
    QRect start = target;
    if (detailTrigger) start = QRect(detailTrigger->mapToGlobal(QPoint(0, 0)), detailTrigger->size());
    dlg->setGeometry(start);
    dlg->setWindowOpacity(0.0);
    dlg->show();
    auto *ga = new QPropertyAnimation(dlg, "geometry", dlg);
    ga->setDuration(330);
    ga->setStartValue(start);
    ga->setEndValue(target);
    ga->setEasingCurve(QEasingCurve::OutCubic);
    ga->start(QAbstractAnimation::DeleteWhenStopped);
    auto *oa = new QPropertyAnimation(dlg, "windowOpacity", dlg);
    oa->setDuration(200);
    oa->setStartValue(0.0);
    oa->setEndValue(1.0);
    oa->start(QAbstractAnimation::DeleteWhenStopped);
    dlg->setFocus();
}

void MainWindow::doSelfCheck(bool announce)
{
    if (announce) note("重新运行依赖自检…");
    rpc->call("selfcheck", {}, [this, announce](const QJsonObject &o) {
        QJsonObject r = o.value("result").toObject();
        selfCheckOk = r.value("ok").toBool(false);
        QStringList lines;
        int n = 0, nok = 0;
        for (auto v : r.value("checks").toArray()) {
            auto c = v.toObject();
            bool ok = c.value("ok").toBool();
            ++n; if (ok) ++nok;
            lines << QString("%1 %2%3").arg(ok ? "✓" : "✗").arg(c.value("name").toString())
                         .arg(ok || c.value("detail").toString().isEmpty() ? "" : "  (" + c.value("detail").toString() + ")");
        }
        selfTestChecks = n;
        checksLab->setText(lines.join("\n"));
        settingsSelfCheckLab->setText(QString("自检 %1/%2 通过").arg(nok).arg(n));
        if (announce) {
            note(selfCheckOk ? QString("✓ 自检 %1/%1 通过").arg(n) : QString("✗ 自检未通过（%1/%2）").arg(nok).arg(n));
            appendLog("[selfcheck] " + QString("%1/%2").arg(nok).arg(n));
            if (selfCheckOk) loadOptions();
            return;
        }
        stateLab->setText(selfCheckOk ? "未连接 · 自检通过，可连接" : "自检未通过 —— 请先修复环境（看上方清单）");
        note(selfCheckOk ? "✓ 自检通过 · 未连接 · 等待连接设备" : "✗ 自检未通过 · 看「连接」页清单");
        if (selfCheckOk) loadOptions();
        else if (selfTestMode) { selfTestStarted = true; QTimer::singleShot(100, this, [this] { selfTestRun(); }); }
    });
}

void MainWindow::loadOptions()
{
    rpc->call("options", {}, [this](const QJsonObject &o) {
        QJsonObject r = o.value("result").toObject();
        lastOptions = r;
        auto fill = [](QComboBox *b, const QJsonArray &arr, const QString &idKey, const QString &labKey) {
            b->clear();
            for (auto v : arr) { auto ob = v.toObject(); b->addItem(ob.value(labKey).toString(), ob.value(idKey).toString()); }
        };
        fill(modeBox, r.value("modes").toArray(), "id", "label");
        fill(viaBox, r.value("vias").toArray(), "id", "label");
        daBox->clear(); for (auto v : r.value("da").toArray()) daBox->addItem(v.toString(), v.toString());
        authBox->clear(); for (auto v : r.value("auth").toArray()) authBox->addItem(v.toString(), v.toString());
        preBox->clear(); preBox->addItem("（默认）", "");
        for (auto v : r.value("preloader").toArray()) preBox->addItem(v.toString(), v.toString());
        auto d = r.value("defaults").toObject();
        auto sel = [](QComboBox *b, const QString &val) { int i = b->findData(val); if (i >= 0) b->setCurrentIndex(i); };
        sel(modeBox, d.value("mode").toString()); sel(viaBox, d.value("via").toString());
        sel(daBox, d.value("da").toString()); sel(authBox, d.value("auth").toString());
        appendLog(QString("[options] %1 modes · %2 DA · %3 chips · %4 auth")
                  .arg(modeBox->count()).arg(daBox->count()).arg(r.value("chips").toArray().size()).arg(authBox->count()));
        doScan();
    });
}

void MainWindow::doScan()
{
    rpc->call("scan", {}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        QString keep = portBox->currentData().toString();
        portBox->clear(); portBox->addItem("自动（USB）", "");
        for (auto v : r.value("ports").toArray()) {
            auto p = v.toObject();
            portBox->addItem(p.value("device").toString() + "  " + p.value("desc").toString(), p.value("device").toString());
        }
        int i = portBox->findData(keep); if (i >= 0) portBox->setCurrentIndex(i);
        QStringList usb;
        for (auto v : r.value("usb").toArray()) { auto u = v.toObject(); usb << (u.value("vid").toString() + ":" + u.value("pid").toString()); }
        appendLog("[scan] COM: " + QString::number(r.value("ports").toArray().size()) + " · USB: " + (usb.isEmpty() ? "无" : usb.join(", ")));
        if (selfTestMode && !selfTestStarted) {
            selfTestStarted = true;
            QTimer::singleShot(120, this, [this] { selfTestRun(); });
        }
    });
}

void MainWindow::doConnect()
{
    if (!selfCheckOk) { stateLab->setText("自检未通过，不能连接"); note("自检未通过，不能连接"); return; }
    if (connected) { note("已经连接"); return; }
    QJsonObject p;
    p["mode"] = modeBox->currentData().toString();
    p["via"] = viaBox->currentData().toString();
    p["port"] = portBox->currentData().toString();
    p["da"] = daBox->currentData().toString();
    p["auth"] = authBox->currentData().toString();
    p["preloader"] = preBox->currentData().toString();
    p["timeout"] = 120;
    stateLab->setText("连接中… 等待设备（关手机 → 插线，不按键）");
    note("连接中… 等待设备握手");
    setBg(Bg::Connecting);
    connectBtn->setEnabled(false);
    QTimer::singleShot(15000, this, [this] {
        if (bgState == Bg::Connecting && !connected)
            note("仍在等待设备握手… 请确认：手机已关机 → 插线（不要按任何键）；BROM 模式按住音量键再插线");
    });
    rpc->call("connect", p, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(true);
        if (ok) {
            connected = true;
            QString extra = r.value("fallback").toBool() ? QString(" · C16 卡 MEID → 已自动跳过 0xE1 (C17)") : QString();
            stateLab->setText(QString("已连接 · GPT %1 行 · %2 个分区%3").arg(r.value("gptLines").toInt()).arg(r.value("partitions").toInt()).arg(extra));
            note(QString("✓ 已连接 · GPT %1 行 · %2 个分区%3").arg(r.value("gptLines").toInt()).arg(r.value("partitions").toInt()).arg(extra));
            if (r.value("fallback").toBool()) {
                int ci = modeBox->findData("C17");
                if (ci >= 0) modeBox->setCurrentIndex(ci);
            }
            setBg(Bg::Connected);
            disconnectBtn->setEnabled(true);
            if (stack->currentIndex() == 1) loadPartitions();
        } else {
            QString e = errOf(o);
            if (e.isEmpty()) e = "连接失败（无 @@DSH_READY@@）";
            stateLab->setText("连接失败：" + e);
            note("✗ 连接失败：" + e);
            appendLog("[connect] ✗ " + e);
            setBg(Bg::Error);
            connectBtn->setEnabled(true);
        }
    });
}

void MainWindow::doDisconnect()
{
    rpc->call("disconnect", {}, [this](const QJsonObject &) {
        connected = false;
        connectBtn->setEnabled(true); disconnectBtn->setEnabled(false);
        stateLab->setText("已断开");
        note("已断开");
        setBg(Bg::Idle);
    });
}

// ================================================================== partitions
void MainWindow::loadPartitions()
{
    if (!connected) { partCountLab->setText("未连接 · 先到「连接」页连接设备"); return; }
    partCountLab->setText("读取 printgpt …");
    rpc->call("partitions", {}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (!o.value("ok").toBool() || !r.value("ok").toBool(false)) {
            partCountLab->setText("读取失败：" + errOf(o));
            return;
        }
        partArr = r.value("partitions").toArray();
        fillPartTable();
        if (stack->currentIndex() == 2) fillBackupTable();
    });
}

void MainWindow::fillPartTable()
{
    QString q = partFilter ? partFilter->text().trimmed().toLower() : QString();
    partTable->setRowCount(0);
    int shown = 0;
    for (auto v : partArr) {
        auto p = v.toObject();
        QString name = p.value("name").toString();
        if (!q.isEmpty() && !name.toLower().contains(q)) continue;
        int row = partTable->rowCount();
        partTable->insertRow(row);
        partTable->setItem(row, 0, new QTableWidgetItem(name));
        partTable->setItem(row, 1, new QTableWidgetItem(p.value("offset").toString()));
        partTable->setItem(row, 2, new QTableWidgetItem(p.value("size").toString()));
        QString t = p.value("type").toString();
        if (t.isEmpty()) t = name.endsWith("_a") ? "A 槽" : (name.endsWith("_b") ? "B 槽" : "—");
        partTable->setItem(row, 3, new QTableWidgetItem(t));
        ++shown;
    }
    partCountLab->setText(QString("共 %1 个分区 · 显示 %2").arg(partArr.size()).arg(shown));
}

void MainWindow::doPartRead()
{
    if (!connected) { note("请先连接设备"); return; }
    QString nm = partName->text().trimmed();
    if (nm.isEmpty()) { note("先在表中选一个分区（或填分区名）"); return; }
    QString path = partPath->text().trimmed();
    if (path.isEmpty()) {
        path = QFileDialog::getSaveFileName(this, "保存分区镜像 " + nm, nm + ".bin", "镜像 (*.bin *.img);;所有文件 (*.*)");
        if (path.isEmpty()) return;
        partPath->setText(path);
    }
    QJsonObject pr; pr["name"] = nm; pr["path"] = path;
    note("读取 " + nm + " → " + path + " …");
    setBg(Bg::Busy);
    appendLog("[read] " + nm + " → " + path);
    rpc->call("read", pr, [this, nm, path](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        appendLog("[read] " + QString(ok ? "✓ " : "✗ ") + nm + " rc=" + QString::number(r.value("rc").toInt(-1)));
        if (!r.value("text").toString().isEmpty()) appendLog(r.value("text").toString().right(3000));
        note(ok ? ("✓ 已读取 " + nm + " → " + path) : ("✗ 读取失败：" + errOf(o)));
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

void MainWindow::doPartWrite()
{
    if (!connected) { note("请先连接设备"); return; }
    QString nm = partName->text().trimmed();
    if (nm.isEmpty()) { note("先选分区"); return; }
    QString path = partPath->text().trimmed();
    if (path.isEmpty() || !QFile::exists(path)) {
        path = QFileDialog::getOpenFileName(this, "选择要写入 " + nm + " 的镜像", path, "镜像 (*.img *.bin);;所有文件 (*.*)");
        if (path.isEmpty()) return;
        partPath->setText(path);
    }
    if (!confirm("确认写入 " + nm, QString("将把\n%1\n写入分区 %2。\n\n写错分区可能导致设备无法启动，确定继续？").arg(path, nm))) return;
    QJsonObject pr; pr["name"] = nm; pr["path"] = path;
    note("写入 " + nm + " ← " + path + " …");
    setBg(Bg::Busy);
    appendLog("[write] " + nm + " ← " + path);
    rpc->call("write", pr, [this, nm](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        appendLog("[write] " + QString(ok ? "✓ " : "✗ ") + nm + " rc=" + QString::number(r.value("rc").toInt(-1)));
        if (!r.value("text").toString().isEmpty()) appendLog(r.value("text").toString().right(3000));
        note(ok ? ("✓ 写入完成 " + nm) : ("✗ 写入失败：" + errOf(o)));
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

void MainWindow::doPartErase()
{
    if (!connected) { note("请先连接设备"); return; }
    QString nm = partName->text().trimmed();
    if (nm.isEmpty()) { note("先选分区"); return; }
    if (!confirm("确认擦除 " + nm, "擦除分区 " + nm + "？\n\n数据不可恢复（这台 DA 的 erase 实测可能报 xread: Wrong length）。")) return;
    QJsonObject pr; pr["name"] = nm;
    note("擦除 " + nm + " …");
    setBg(Bg::Busy);
    appendLog("[erase] " + nm);
    rpc->call("erase", pr, [this, nm](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        appendLog("[erase] " + QString(ok ? "✓ " : "✗ ") + nm + " rc=" + QString::number(r.value("rc").toInt(-1)));
        if (!r.value("text").toString().isEmpty()) appendLog(r.value("text").toString().right(3000));
        note(ok ? ("✓ 已擦除 " + nm) : ("✗ 擦除失败：" + errOf(o)));
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

// ====================================================================== backup
void MainWindow::fillBackupTable()
{
    bkTable->setRowCount(0);
    for (auto v : partArr) {
        auto p = v.toObject();
        QString name = p.value("name").toString();
        int row = bkTable->rowCount();
        bkTable->insertRow(row);
        auto *it = new QTableWidgetItem(name);
        it->setFlags(it->flags() | Qt::ItemIsUserCheckable);
        it->setCheckState(criticalParts.contains(name) ? Qt::Checked : Qt::Unchecked);
        bkTable->setItem(row, 0, it);
        bkTable->setItem(row, 1, new QTableWidgetItem(p.value("size").toString()));
        bkTable->setItem(row, 2, new QTableWidgetItem(criticalParts.contains(name) ? "关键" : (name == "userdata" ? "数据" : "普通")));
    }
}

void MainWindow::setBkChecks(int mode)
{
    for (int r = 0; r < bkTable->rowCount(); ++r) {
        auto *it = bkTable->item(r, 0);
        if (!it) continue;
        QString name = it->text();
        bool on = false;
        if (mode == 0) on = criticalParts.contains(name);
        else if (mode == 1) on = (name != "userdata" || (bkIncludeUserdata && bkIncludeUserdata->isChecked()));
        it->setCheckState(on ? Qt::Checked : Qt::Unchecked);
    }
}

QStringList MainWindow::bkSelected()
{
    QStringList out;
    for (int r = 0; r < bkTable->rowCount(); ++r) {
        auto *it = bkTable->item(r, 0);
        if (it && it->checkState() == Qt::Checked) out << it->text();
    }
    return out;
}

void MainWindow::doBackup()
{
    if (!connected) { note("请先连接设备"); return; }
    QString dir = bkDir->text().trimmed();
    if (dir.isEmpty()) {
        dir = QFileDialog::getExistingDirectory(this, "选择备份目录", QDir::homePath());
        if (dir.isEmpty()) return;
        bkDir->setText(dir);
    }
    QStringList names = bkSelected();
    if (names.isEmpty()) { note("先勾选要备份的分区"); return; }
    if (!confirm("确认备份", QString("将备份 %1 个分区 →\n%2\n\n每分区写 <分区>.bin + manifest.json（SHA256）。继续？").arg(names.size()).arg(dir))) return;
    note(QString("备份 %1 个分区 → %2 …").arg(names.size()).arg(dir));
    setBg(Bg::Busy);
    appendLog(QString("[backup] %1 个分区 → %2").arg(names.size()).arg(dir));
    QJsonObject pr; pr["names"] = QJsonArray::fromStringList(names); pr["dir"] = dir;
    rpc->call("backup", pr, [this, dir](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        int okc = r.value("okCount").toInt(), tot = r.value("total").toInt();
        if (o.value("ok").toBool() && !r.value("error").toString().isEmpty()) note("✗ " + r.value("error").toString());
        bkStatus->setText(QString("%1 备份 %2/%3 → %4").arg(ok ? "✓" : "✗").arg(okc).arg(tot).arg(dir));
        appendLog(QString("[backup] %1/%2 → %3").arg(okc).arg(tot).arg(dir));
        if (okc > 0) doVerify();
        else setBg(connected ? Bg::Error : Bg::Idle);
    });
}

void MainWindow::doVerify()
{
    QString dir = bkDir->text().trimmed();
    if (dir.isEmpty()) { note("先选备份目录"); return; }
    bkStatus->setText("校验 manifest.json / SHA256 …");
    rpc->call("verify", QJsonObject{{"dir", dir}}, [this, dir](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        auto bad = r.value("bad").toArray();
        QStringList bs; for (auto b : bad) bs << b.toString();
        bkStatus->setText(ok ? QString("✓ 校验通过 · %1 个文件 SHA256/size 一致").arg(r.value("total").toInt())
                             : QString("✗ 校验失败（%1 项）：%2").arg(bs.size()).arg(bs.mid(0, 4).join("；")));
        appendLog("[verify] " + bkStatus->text());
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

void MainWindow::doRestore()
{
    if (!connected) { note("请先连接设备"); return; }
    QString dir = bkDir->text().trimmed();
    if (dir.isEmpty()) { note("先选备份目录"); return; }
    if (!confirm("确认恢复", QString("将先校验 %1 的 manifest.json（SHA256/size），通过后逐分区 w 写回设备。\n\n校验不过会直接拒绝。继续？").arg(dir))) return;
    note("恢复（先强校验）…");
    setBg(Bg::Busy);
    appendLog("[restore] ← " + dir);
    rpc->call("restore", QJsonObject{{"dir", dir}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        int okc = r.value("okCount").toInt(), tot = r.value("total").toInt();
        QString errs = r.value("error").toString();
        if (ok) bkStatus->setText(QString("✓ 恢复完成 %1/%2").arg(okc).arg(tot));
        else if (!errs.isEmpty()) bkStatus->setText("✗ " + errs);
        else {
            auto ea = r.value("errors").toArray();
            QString ee = ea.isEmpty() ? QString("未知原因") : ea.at(0).toString();
            bkStatus->setText(QString("✗ 恢复中断 %1/%2：%2").arg(okc).arg(tot).arg(ee));
        }
        appendLog("[restore] " + bkStatus->text());
        note(ok ? bkStatus->text() : "恢复失败（看日志）");
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

// ======================================================================= flash
void MainWindow::doFlashPlan()
{
    if (!connected) { note("请先连接设备"); return; }
    QString d = flDir->text().trimmed();
    if (d.isEmpty()) { note("先选 images 目录"); return; }
    flInfo->setText("生成计划中…");
    appendLog("[flash_plan] " + d);
    rpc->call("flash_plan", QJsonObject{{"dir", d}}, [this, d](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (!o.value("ok").toBool() || !r.value("ok").toBool(false)) {
            flInfo->setText("✗ " + errOf(o));
            return;
        }
        flPlanDir = d;
        auto imgs = r.value("images").toArray();
        flTable->setRowCount(0);
        for (auto v : imgs) {
            auto im = v.toObject();
            int row = flTable->rowCount(); flTable->insertRow(row);
            auto *ck = new QTableWidgetItem(""); ck->setFlags(ck->flags() | Qt::ItemIsUserCheckable); ck->setCheckState(Qt::Checked);
            flTable->setItem(row, 0, ck);
            flTable->setItem(row, 1, new QTableWidgetItem(im.value("name").toString()));
            flTable->setItem(row, 2, new QTableWidgetItem(hsize((qint64)im.value("size").toDouble())));
            QString kind = im.value("kind").toString();
            QStringList tg; for (auto t : im.value("targets").toArray()) tg << t.toString();
            flTable->setItem(row, 3, new QTableWidgetItem(kind == "gpt" ? (tg.size() > 1 ? "GPT · A/B 双槽" : "GPT") : "super 逻辑"));
            flTable->setItem(row, 4, new QTableWidgetItem(tg.join(", ")));
        }
        auto tot = r.value("totals").toObject();
        QStringList un; for (auto u : r.value("unmatched").toArray()) un << u.toString();
        flInfo->setText(QString("计划：%1 个镜像 → %2 步（GPT %3 · super 逻辑 %4）· LP %5%6")
                        .arg(imgs.size()).arg(tot.value("steps").toInt()).arg(tot.value("gpt").toInt())
                        .arg(tot.value("logical").toInt()).arg(r.value("lpFound").toBool() ? "已读到" : "未读到")
                        .arg(un.isEmpty() ? QString() : (" · 未匹配：" + un.join(", "))));
        note(QString("计划已生成：%1 步").arg(tot.value("steps").toInt()));
        if (ringGauge) {
            ringGauge->setValue(0);
            ringGauge->setActive(false);
            ringGauge->setCaption(QString::fromUtf8("计划 %1 步 · 待刷入").arg(tot.value("steps").toInt()));
        }
    });
}

void MainWindow::doFlash()
{
    if (!connected) { note("请先连接设备"); return; }
    if (flPlanDir.isEmpty() || flPlanDir != flDir->text().trimmed()) { note("先点「生成计划」"); return; }
    QStringList only;
    for (int r0 = 0; r0 < flTable->rowCount(); ++r0) {
        auto *ck = flTable->item(r0, 0); auto *nm = flTable->item(r0, 1);
        if (ck && nm && ck->checkState() == Qt::Checked) only << nm->text();
    }
    if (only.isEmpty()) { note("勾选要刷入的镜像"); return; }
    if (!confirm("确认刷入", QString("将写入 %1 个镜像：\n%2\n\nGPT 分区写 A/B 双槽；super 逻辑写绝对偏移 wo。失败即停。\n确定开始？").arg(only.size()).arg(only.join(", ")))) return;
    QJsonObject pr; pr["dir"] = flPlanDir; pr["only"] = QJsonArray::fromStringList(only);
    note("刷入中… " + only.join(", "));
    setBg(Bg::Busy);
    appendLog("[flash] only=" + only.join(","));
    if (ringGauge) { ringGauge->setValue(0); ringGauge->setActive(true); ringGauge->setCaption(QString::fromUtf8("正在写入…")); }
    rpc->call("flash", pr, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        int done = r.value("done").toInt(), total = r.value("total").toInt();
        if (ok) {
            note(QString("✓ 刷入完成 %1/%2 步").arg(done).arg(total));
            flInfo->setText(QString("✓ 刷入完成 %1/%2 步").arg(done).arg(total));
            appendLog("[flash] ✓ " + QString("%1/%2").arg(done).arg(total));
        } else {
            auto f = r.value("failed").toObject();
            QString s = f.isEmpty() ? errOf(o)
                       : QString("第 %1 步 %2 失败 rc=%3：%4").arg(f.value("i").toInt()).arg(f.value("target").toString())
                                                  .arg(f.value("rc").toInt()).arg(f.value("text").toString().left(200));
            note("✗ 刷入失败：" + s);
            flInfo->setText("✗ 刷入失败：" + s + "（后续未写；建议重连后再试）");
            appendLog("[flash] ✗ " + s);
        }
        if (ringGauge) {
            ringGauge->setActive(false);
            if (ok) {
                ringGauge->setValue(1.0);
                ringGauge->setCaption(QString::fromUtf8("✓ 刷入完成 %1/%2").arg(done).arg(total));
            } else {
                ringGauge->setCaption(QString::fromUtf8("✗ 刷入失败"));
            }
        }
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

// ========================================================================= GPT
void MainWindow::gptSetOut(const QString &s) { gptOut->appendPlainText(s); appendLog("[gpt] " + s); }

void MainWindow::doGptVerifyCurrent()
{
    if (!connected) { note("请先连接设备"); return; }
    gptSetOut("校验当前 GPT（ro 0x0 + 盘尾备份）…");
    rpc->call("gpt_verify", {}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (r.value("ok").toBool(false)) {
            auto s = r.value("summary").toObject();
            gptSetOut(QString("✓ GPT 校验通过 · 分区 %1 · 扇区 %2 · 总扇区 %3 · 磁盘 GUID %4")
                      .arg(s.value("partitions").toInt()).arg(s.value("sector_size").toInt())
                      .arg((qint64)s.value("total_sectors").toDouble()).arg(s.value("disk_guid").toString()));
            note("✓ GPT 校验通过");
            setBg(Bg::Connected);
        } else {
            QStringList es; for (auto e : r.value("errors").toArray()) es << e.toString();
            gptSetOut("✗ GPT 校验失败：" + (es.isEmpty() ? errOf(o) : es.join("；")));
            note("✗ GPT 校验失败");
            setBg(Bg::Error);
        }
    });
}

void MainWindow::doGptVerifyDir()
{
    QString d = gptDir->text().trimmed();
    if (d.isEmpty()) { note("先选 GPT 备份目录"); return; }
    gptSetOut("校验备份目录 " + d + " …");
    rpc->call("gpt_verify", QJsonObject{{"dir", d}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (r.value("ok").toBool(false)) gptSetOut("✓ 备份 GPT 校验通过（CRC32 / 结构 / MBR）");
        else {
            QStringList es; for (auto e : r.value("errors").toArray()) es << e.toString();
            gptSetOut("✗ 备份 GPT 无效：" + (es.isEmpty() ? errOf(o) : es.join("；")));
        }
    });
}

void MainWindow::doGptBackup()
{
    if (!connected) { note("请先连接设备"); return; }
    QString d = gptDir->text().trimmed();
    if (d.isEmpty()) {
        d = QFileDialog::getExistingDirectory(this, "选择 GPT 备份目录", QDir::homePath());
        if (d.isEmpty()) return;
        gptDir->setText(d);
    }
    gptSetOut("读取当前 GPT → " + d + " …");
    setBg(Bg::Busy);
    rpc->call("gpt_backup", QJsonObject{{"dir", d}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (r.value("ok").toBool(false)) {
            gptSetOut(QString("✓ 已备份 GPT → %1（%2 个分区；pgpt.bin / sgpt.bin / gpt.json）").arg(r.value("out").toString()).arg(r.value("partitions").toInt()));
            note("✓ GPT 备份完成");
        } else {
            gptSetOut("✗ GPT 备份失败：" + errOf(o));
            note("✗ GPT 备份失败");
        }
        setBg(connected ? Bg::Connected : Bg::Idle);
    });
}

void MainWindow::doGptRestore()
{
    if (!connected) { note("请先连接设备"); return; }
    QString d = gptDir->text().trimmed();
    if (d.isEmpty()) { note("先选 GPT 备份目录"); return; }
    if (!confirm("确认恢复 GPT", QString("将按 %1 的备份恢复 GPT：写备份 GPT → 主 GPT → 读回校验。\n写错分区表可能无法开机。确定？").arg(d))) return;
    gptSetOut("恢复 GPT ← " + d + " …");
    setBg(Bg::Busy);
    rpc->call("gpt_restore", QJsonObject{{"dir", d}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (r.value("ok").toBool(false)) { gptSetOut("✓ GPT 已恢复，读回校验通过"); note("✓ GPT 恢复完成"); loadPartitions(); }
        else { gptSetOut("✗ GPT 恢复失败：" + errOf(o)); note("✗ GPT 恢复失败"); }
        setBg(connected ? Bg::Connected : Bg::Idle);
    });
}

void MainWindow::doGptRebuild()
{
    if (!connected) { note("请先连接设备"); return; }
    QString sp = gptScatter->text().trimmed();
    if (sp.isEmpty()) { note("先选完整 scatter.txt（含 pgpt / sgpt）"); return; }
    if (!confirm("确认重建 GPT（实验性）", "将按完整 Scatter 生成新的 GPT 并写入设备：\n分区类型 GUID = EFI Basic Data，唯一 GUID 随机生成。\n这会覆盖当前 GPT。确定？")) return;
    gptSetOut("从 scatter 重建 GPT …");
    setBg(Bg::Busy);
    rpc->call("gpt_rebuild", QJsonObject{{"scatter", sp}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (r.value("ok").toBool(false)) {
            gptSetOut(QString("✓ GPT 重建完成 · %1 个分区 · 输出 %2").arg(r.value("partitions").toInt()).arg(r.value("out").toString()));
            note("✓ GPT 重建完成");
            loadPartitions();
        } else {
            gptSetOut("✗ GPT 重建失败：" + errOf(o));
            note("✗ GPT 重建失败");
        }
        setBg(connected ? Bg::Connected : Bg::Idle);
    });
}

// ======================================================================= super
void MainWindow::doSuperInfo()
{
    QString p = supImg->text().trimmed();
    if (p.isEmpty()) { note("先选 super.img"); return; }
    supStatus->setText("解析 LP metadata …");
    rpc->call("super_info", QJsonObject{{"path", p}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (!r.value("ok").toBool(false)) { supStatus->setText("✗ " + errOf(o)); return; }
        auto arr = r.value("partitions").toArray();
        supTable->setRowCount(0);
        for (auto v : arr) {
            auto p = v.toObject(); int row = supTable->rowCount(); supTable->insertRow(row);
            supTable->setItem(row, 0, new QTableWidgetItem(p.value("name").toString()));
            supTable->setItem(row, 1, new QTableWidgetItem(p.value("sizeText").toString()));
            supTable->setItem(row, 2, new QTableWidgetItem(p.value("group").toString()));
        }
        supStatus->setText(QString("super：%1 个逻辑分区 · 逻辑块 %2 B · 组：%3")
                           .arg(arr.size()).arg(r.value("logical_block_size").toInt()).arg(r.value("groups").toVariant().toStringList().join(", ")));
        note(QString("super 逻辑分区 %1 个").arg(arr.size()));
    });
}

void MainWindow::doSuperExtract()
{
    QString p = supImg->text().trimmed();
    QString out = supOut->text().trimmed();
    if (p.isEmpty()) { note("先选 super.img"); return; }
    if (out.isEmpty()) { note("先选输出目录"); return; }
    supStatus->setText("解包 super → " + out + " …");
    setBg(Bg::Busy);
    appendLog("[super_extract] " + p + " → " + out);
    rpc->call("super_extract", QJsonObject{{"path", p}, {"outdir", out}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (r.value("ok").toBool(false)) {
            auto files = r.value("files").toArray();
            supStatus->setText(QString("✓ 已解出 %1 个逻辑分区镜像 → %2").arg(files.size()).arg(r.value("out").toString()));
            note("✓ super 解包完成");
        } else {
            supStatus->setText("✗ super 解包失败：" + errOf(o));
            note("✗ super 解包失败");
        }
        setBg(connected ? Bg::Connected : Bg::Idle);
    });
}

void MainWindow::doSuperPack()
{
    QString p = supDef->text().trimmed();
    if (p.isEmpty()) { note("先选 super_def.json（或固件目录）"); return; }
    if (!confirm("确认合成 super.img", "将按 super_def.json 的布局调用 lpmake 合成 super.img（纯本地，不碰设备）。继续？")) return;
    supStatus->setText("合成 super.img …（lpmake）");
    setBg(Bg::Busy);
    appendLog("[super_pack] " + p);
    QJsonObject pr; pr["path"] = p;
    if (!supOut->text().trimmed().isEmpty()) pr["outdir"] = supOut->text().trimmed();
    if (!supFullota->text().trimmed().isEmpty()) pr["fullota"] = supFullota->text().trimmed();
    rpc->call("super_pack", pr, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = r.value("ok").toBool(false);
        if (ok) { supStatus->setText("✓ super.img 合成完成 → " + r.value("out").toString()); note("✓ super.img 已生成"); }
        else { supStatus->setText("✗ super 合成失败：" + (r.value("error").toString().isEmpty() ? r.value("text").toString().right(300) : r.value("error").toString())); note("✗ super 合成失败"); }
        if (!r.value("text").toString().isEmpty()) appendLog(r.value("text").toString().right(4000));
        setBg(connected ? Bg::Connected : Bg::Idle);
    });
}

// ===================================================================== payload
void MainWindow::doPayloadInfo()
{
    QString p = plPath->text().trimmed();
    if (p.isEmpty()) { note("先选 payload.bin / OTA ZIP"); return; }
    plStatus->setText("解析 payload manifest …");
    appendLog("[payload_info] " + p);
    rpc->call("payload_info", QJsonObject{{"path", p}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (!r.value("ok").toBool(false)) { plStatus->setText("✗ " + errOf(o)); return; }
        auto arr = r.value("partitions").toArray();
        plTable->setRowCount(0);
        for (auto v : arr) {
            auto p = v.toObject(); int row = plTable->rowCount(); plTable->insertRow(row);
            auto *it = new QTableWidgetItem(""); it->setFlags(it->flags() | Qt::ItemIsUserCheckable); it->setCheckState(Qt::Checked);
            plTable->setItem(row, 0, it);
            plTable->setItem(row, 1, new QTableWidgetItem(p.value("name").toString()));
            plTable->setItem(row, 2, new QTableWidgetItem(p.value("sizeText").toString()));
        }
        plStatus->setText(QString("payload：%1 个分区（勾选后「解包所选」）").arg(arr.size()));
        note(QString("payload 分区 %1 个").arg(arr.size()));
    });
}

void MainWindow::doPayloadExtract()
{
    QString p = plPath->text().trimmed();
    QString out = plOut->text().trimmed();
    if (p.isEmpty()) { note("先选 payload.bin / OTA ZIP"); return; }
    if (out.isEmpty()) { note("先选输出目录"); return; }
    QStringList names;
    for (int r = 0; r < plTable->rowCount(); ++r) {
        auto *ck = plTable->item(r, 0); auto *nm = plTable->item(r, 1);
        if (ck && nm && ck->checkState() == Qt::Checked) names << nm->text();
    }
    QJsonObject pr; pr["path"] = p; pr["outdir"] = out;
    if (!names.isEmpty()) pr["names"] = QJsonArray::fromStringList(names);
    plStatus->setText("解包中… " + QString::number(names.isEmpty() ? plTable->rowCount() : names.size()) + " 个分区");
    setBg(Bg::Busy);
    appendLog("[payload_extract] " + p + " → " + out);
    rpc->call("payload_extract", pr, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (r.value("ok").toBool(false)) {
            auto files = r.value("files").toArray();
            plStatus->setText(QString("✓ 已解出 %1 个镜像 → %2").arg(files.size()).arg(r.value("out").toString()));
            note("✓ payload 解包完成");
        } else {
            plStatus->setText("✗ 解包失败：" + errOf(o));
            note("✗ payload 解包失败");
        }
        setBg(connected ? Bg::Connected : Bg::Idle);
    });
}

// ========================================================================== LK
static QString jsonAt(const QJsonValue &v)
{
    if (v.isDouble()) return QString("0x%1").arg((quint64)v.toDouble(), 0, 16);
    if (v.isString()) return v.toString();
    return v.toVariant().toString();
}

void MainWindow::doLkAnalyze()
{
    QString p = lkPath->text().trimmed();
    if (p.isEmpty()) { note("先选 lk.img"); return; }
    lkStatus->setText("分析中（只读，不写文件）…");
    lkLog->setPlainText("");
    rpc->call("lk_analyze", QJsonObject{{"path", p}}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        auto hits = r.value("hits").toArray();
        lkTable->setRowCount(0);
        for (auto v : hits) {
            auto h = v.toObject(); int row = lkTable->rowCount(); lkTable->insertRow(row);
            lkTable->setItem(row, 0, new QTableWidgetItem(h.value("name").toString()));
            lkTable->setItem(row, 1, new QTableWidgetItem(h.value("desc").toString()));
            lkTable->setItem(row, 2, new QTableWidgetItem(jsonAt(h.value("at"))));
            lkTable->setItem(row, 3, new QTableWidgetItem(jsonAt(h.value("result"))));
        }
        lkLog->setPlainText(r.value("text").toString());
        if (!r.value("ok").toBool(false) && hits.isEmpty()) {
            lkStatus->setText("✗ " + (r.value("error").toString().isEmpty() ? "分析失败（不是 lk.img？）" : r.value("error").toString()));
        } else {
            lkStatus->setText(QString("分析完成：命中 %1 项（未写文件）").arg(hits.size()));
        }
        note(QString("LK 分析：命中 %1 项").arg(hits.size()));
    });
}

void MainWindow::doLkPatch()
{
    QString p = lkPath->text().trimmed();
    if (p.isEmpty()) { note("先选 lk.img"); return; }
    int cats = 0;
    if (lkLock->isChecked()) cats |= 1;
    if (lkOrange->isChecked()) cats |= 2;
    if (lkWp->isChecked()) cats |= 8;
    if (cats == 0) { note("至少勾选一个修补类别"); return; }
    QString out = lkOut->text().trimmed();
    if (!out.isEmpty() && QFileInfo(out).absoluteFilePath() == QFileInfo(p).absoluteFilePath()) { note("输出不能覆盖输入镜像"); return; }
    if (!confirm("确认修补 lk.img", "将按所选类别修补：\n\n" + QString("lkw=%1").arg(cats) + "\n\n生成新的 lk_patched.img（不改原镜像）。\n⚠ 刷前必须清数据。继续？")) return;
    lkStatus->setText("修补中…");
    lkLog->setPlainText("");
    setBg(Bg::Busy);
    appendLog("[lk_patch] " + p + " cats=" + QString::number(cats));
    QJsonObject pr; pr["path"] = p; pr["cats"] = cats;
    if (!out.isEmpty()) pr["out"] = out;
    rpc->call("lk_patch", pr, [this, p](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        auto hits = r.value("hits").toArray();
        lkTable->setRowCount(0);
        for (auto v : hits) {
            auto h = v.toObject(); int row = lkTable->rowCount(); lkTable->insertRow(row);
            lkTable->setItem(row, 0, new QTableWidgetItem(h.value("name").toString()));
            lkTable->setItem(row, 1, new QTableWidgetItem(h.value("desc").toString()));
            lkTable->setItem(row, 2, new QTableWidgetItem(jsonAt(h.value("at"))));
            lkTable->setItem(row, 3, new QTableWidgetItem(jsonAt(h.value("result"))));
        }
        lkLog->setPlainText(r.value("text").toString());
        if (r.value("ok").toBool(false)) {
            QString op = r.value("out").toString();
            lkStatus->setText("✓ 已生成：" + (op.isEmpty() ? "lk_patched.img" : op));
            note("✓ LK 修补完成 → " + op);
        } else {
            lkStatus->setText("✗ 修补未成功：" + (r.value("error").toString().isEmpty() ? "见下方输出" : r.value("error").toString()));
            note("✗ LK 修补失败");
        }
        setBg(connected ? Bg::Connected : Bg::Idle);
    });
}

// ======================================================================= tools
void MainWindow::runToolCmd(const QString &label, const QStringList &argv, bool danger, const QString &dangerText)
{
    if (!connected) { note("请先连接设备"); return; }
    if (danger && !confirm("确认 · " + label, dangerText.isEmpty() ? ("执行 " + argv.join(" ") + " ？") : dangerText)) return;
    QJsonObject pr; pr["argv"] = QJsonArray::fromStringList(argv);
    appendLog("[tool] " + label + ": " + argv.join(" "));
    note("执行中：" + label);
    setBg(Bg::Busy);
    rpc->call("cmd", pr, [this, label](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        QString tx = r.value("text").toString();
        if (!tx.isEmpty()) appendLog(tx.right(8000));
        note((ok ? "✓ " : "✗ ") + label + (ok ? " 完成" : (" 失败：" + errOf(o))));
        appendLog("[tool] " + label + (ok ? " ✓" : " ✗ " + errOf(o)));
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

void MainWindow::doRestart(const QString &target, const QString &label)
{
    if (!connected) { note("请先连接设备"); return; }
    if (!confirm("确认重启", "重启目标：" + label + "\n\n设备会断开当前会话，继续？")) return;
    note("重启 → " + label);
    setBg(Bg::Busy);
    appendLog("[restart] " + target);
    rpc->call("restart", QJsonObject{{"target", target}}, [this, label](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = o.value("ok").toBool() && r.value("ok").toBool(false);
        if (!r.value("text").toString().isEmpty()) appendLog(r.value("text").toString().right(2000));
        note((ok ? "✓ 已发送重启：" : "✗ 重启失败：") + label);
        setBg(connected ? (ok ? Bg::Connected : Bg::Error) : Bg::Idle);
    });
}

void MainWindow::doFastboot(const QString &action)
{
    note("fastboot " + action + " …");
    rpc->call("fastboot", QJsonObject{{"action", action}}, [this, action](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        bool ok = r.value("ok").toBool(false);
        appendLog("[fastboot] " + action + "\n" + r.value("text").toString());
        note(ok ? ("✓ fastboot " + action + " 完成") : ("✗ fastboot 失败：" + errOf(o)));
    });
}

// ===================================================================== catalog
void MainWindow::loadCatalog()
{
    if (catLoaded) return;
    rpc->call("catalog", {}, [this](const QJsonObject &o) {
        auto r = o.value("result").toObject();
        if (!r.value("ok").toBool(false)) { catCountLab->setText("加载失败：" + errOf(o)); return; }
        catLoaded = true;
        catFeatures = r.value("features").toArray();
        catFilter->blockSignals(true);
        catFilter->clear();
        catFilter->addItem("全部分类", "");
        for (auto v : r.value("categories").toArray()) {
            auto c = v.toObject();
            catFilter->addItem(c.value("label").toString(), c.value("id").toString());
        }
        catFilter->blockSignals(false);
        fillCatalog();
    });
}

void MainWindow::fillCatalog()
{
    if (!catLoaded) return;
    QString q = catSearch->text().trimmed().toLower();
    QString cid = catFilter->currentData().toString();
    catList->blockSignals(true);
    catList->clear();
    int shown = 0;
    for (int i = 0; i < catFeatures.size(); ++i) {
        auto f = catFeatures.at(i).toObject();
        if (!cid.isEmpty() && f.value("cat").toString() != cid) continue;
        QString hay = (f.value("title").toString() + " " + f.value("one").toString() + " " +
                       f.value("what").toString() + " " + f.value("when").toString() + " " +
                       f.value("risk").toString()).toLower();
        if (!q.isEmpty() && !hay.contains(q)) continue;
        auto *it = new QListWidgetItem(QString("[%1] %2").arg(f.value("tag").toString(), f.value("title").toString()));
        it->setData(Qt::UserRole, i);
        catList->addItem(it);
        ++shown;
    }
    catList->blockSignals(false);
    catCountLab->setText(QString("显示 %1 / %2 条").arg(shown).arg(catFeatures.size()));
    if (catList->count() > 0 && catList->currentRow() < 0) catList->setCurrentRow(0);
    if (catList->count() == 0) catDetail->setHtml("<p>没有匹配的功能。</p>");
}

void MainWindow::showCatDetail(int idx)
{
    if (idx < 0 || idx >= catFeatures.size()) return;
    auto f = catFeatures.at(idx).toObject();
    auto esc = [](const QString &s) { return s.toHtmlEscaped(); };
    QString h;
    h += "<h2 style='margin:2px 0'>" + esc(f.value("title").toString()) + "</h2>";
    h += "<p style='color:#93a4c4'>[" + esc(f.value("tag").toString()) + "] · " + esc(f.value("one").toString()) + "</p>";
    h += "<p><b>这是什么</b><br>" + esc(f.value("what").toString()) + "</p>";
    h += "<p><b>什么时候用</b><br>" + esc(f.value("when").toString()) + "</p>";
    if (!f.value("risk").toString().isEmpty()) h += "<p><b>要注意</b><br>" + esc(f.value("risk").toString()) + "</p>";
    auto steps = f.value("steps").toArray();
    if (!steps.isEmpty()) {
        h += "<p><b>步骤</b></p><ol>";
        for (auto v : steps) {
            auto s = v.toObject();
            h += "<li><b>" + esc(s.value("title").toString()) + "</b> — " + esc(s.value("detail").toString()) + "</li>";
        }
        h += "</ol>";
    }
    catDetail->setHtml(h);
}

// ========================================================================= log
void MainWindow::copyLogs()
{
    flushLogs();
    QString t = logView->toPlainText();
    QGuiApplication::clipboard()->setText(t);
    note(QString("已复制全部日志（%1 字符）").arg(t.size()));
}

void MainWindow::exportLogs()
{
    flushLogs();
    QString f = QFileDialog::getSaveFileName(this, "导出日志", "mtkdl_log.txt", "文本 (*.txt);;所有文件 (*.*)");
    if (f.isEmpty()) return;
    QFile file(f);
    if (!file.open(QIODevice::WriteOnly | QIODevice::Text)) { note("导出失败：" + file.errorString()); return; }
    file.write(logView->toPlainText().toUtf8());
    file.close();
    note("已导出日志 → " + f);
}

void MainWindow::clearLogs()
{
    logPending.clear();
    logChars = 0;
    logView->clear();
    logBox->clear();
    logCountLab->setText("共 0 字符");
    note("日志已清空");
}

// ==================================================================== settings
void MainWindow::saveSetting(const QString &key, const QJsonValue &val)
{
    QJsonObject s; s[key] = val;
    rpc->call("settings_set", QJsonObject{{"settings", s}}, [](const QJsonObject &) {});
}

void MainWindow::loadSettings()
{
    rpc->call("settings_get", {}, [this](const QJsonObject &o) {
        auto s = o.value("result").toObject().value("settings").toObject();
        QString theme = s.value("theme").toString();
        bool light = theme == "light";
        themeBox->blockSignals(true);
        themeBox->setCurrentIndex(light ? 1 : 0);
        themeBox->blockSignals(false);
        if (light) applyTheme(true);
        if (s.contains("backupDir")) {
            if (bkDir->text().isEmpty()) bkDir->setText(s.value("backupDir").toString());
            if (gptDir->text().isEmpty()) gptDir->setText(s.value("backupDir").toString());
        }
    });
}

// ==================================================================== selftest
void MainWindow::waitFor(std::function<bool()> pred, std::function<void()> then, const QString &what, int tries)
{
    if (pred()) { then(); return; }
    if (tries >= 120) {
        selfTestResults << ("TIMEOUT " + what);
        if (selfTestDeepMode) finishSelfTest(); else selfTestShots(0);
        return;
    }
    QTimer::singleShot(100, this, [this, pred, then, what, tries] { waitFor(pred, then, what, tries + 1); });
}

void MainWindow::selfTestRun()
{
    selfTestResults << QString("selfcheck=%1").arg(selfCheckOk ? 1 : 0);
    selfTestResults << QString("checks=%1").arg(selfTestChecks);
    selfTestResults << QString("pages=%1").arg(stack->count());
    selfTestResults << QString("options_modes=%1").arg(modeBox->count());
    if (!qEnvironmentVariableIsSet("MTKDL_UISELFTEST_MOCK") || !selfCheckOk) { selfTestShots(0); return; }

    // 1) 连接（点真正的「连接设备」按钮）
    connectBtn->click();
    waitFor([this] { return connected; }, [this] {
        selfTestResults << "mock_connect=1";
        // 2) 分区页：表填充 + 选中 boot_a → 读
        navGo(1, navBtns[1]);
        waitFor([this] { return partTable->rowCount() > 0; }, [this] {
            selfTestResults << QString("partitions_rows=%1").arg(partTable->rowCount());
            int r = -1;
            for (int i = 0; i < partTable->rowCount(); ++i) if (partTable->item(i, 0) && partTable->item(i, 0)->text() == "boot_a") { r = i; break; }
            if (r >= 0) partTable->selectRow(r);
            selfTestResults << QString("part_select=%1").arg(partName->text());
            QString readPath = selfTestDir + "/ui_read_boot_a.bin";
            partPath->setText(readPath);
            if (partReadBtn) partReadBtn->click();
            waitFor([this, readPath] { return QFile::exists(readPath) && QFileInfo(readPath).size() > 0; }, [this, readPath] {
                selfTestResults << QString("ui_read_bytes=%1").arg(QFileInfo(readPath).size());
                // 3) 备份页：表 + 备份 3 个分区 → 自动 verify
                navGo(2, navBtns[2]);
                for (int i = 0; i < bkTable->rowCount(); ++i) if (auto *it = bkTable->item(i, 0)) it->setCheckState(Qt::Unchecked);
                for (int i = 0; i < bkTable->rowCount(); ++i) {
                    auto *it = bkTable->item(i, 0);
                    if (it && (it->text() == "boot_a" || it->text() == "nvram" || it->text() == "persist")) it->setCheckState(Qt::Checked);
                }
                bkDir->setText(selfTestDir + "/ui_backup");
                bkBackupBtn->click();
                waitFor([this] { return bkStatus->text().contains("校验通过"); }, [this] {
                    selfTestResults << "ui_backup_verify=1";
                    // 4) 刷入页：准备 images（boot.img / system.img）→ 生成计划
                    navGo(3, navBtns[3]);
                    QString imgDir = selfTestDir + "/ui_images";
                    QDir().mkpath(imgDir);
                    QFile f1(imgDir + "/boot.img"); f1.open(QIODevice::WriteOnly); f1.write(QByteArray(32768, '\x11')); f1.close();
                    QFile f2(imgDir + "/system.img"); f2.open(QIODevice::WriteOnly); f2.write(QByteArray(51200, '\x22')); f2.close();
                    flDir->setText(imgDir);
                    flPlanBtn->click();
                    waitFor([this] { return flTable->rowCount() > 0; }, [this] {
                        selfTestResults << QString("flash_plan_rows=%1").arg(flTable->rowCount());
                        // 点「开始刷入」真的写虚拟盘（boot→boot_a/boot_b，system→super 逻辑）
                        flFlashBtn->click();
                        waitFor([this] { return flInfo->text().contains("刷入完成"); }, [this] {
                            selfTestResults << "ui_flash=1";
                            // 5) GPT 页：校验当前 + 备份
                            navGo(4, navBtns[4]);
                            gptVerifyBtn->click();
                            waitFor([this] { return gptOut->toPlainText().contains("GPT 校验通过"); }, [this] {
                                selfTestResults << "ui_gpt_verify=1";
                                gptDir->setText(selfTestDir + "/ui_gpt");
                                gptBackupBtn->click();
                                waitFor([this] { return QFile::exists(selfTestDir + "/ui_gpt/pgpt.bin"); }, [this] {
                                    selfTestResults << "ui_gpt_backup=1";
                                    // 6) 大全页：95 条
                                    navGo(9, navBtns[9]);
                                    waitFor([this] { return catList->count() > 0; }, [this] {
                                        selfTestResults << QString("catalog_rows=%1").arg(catList->count());
                                        // 6b) 深测：每页的写/擦/恢复/GPT/super/payload/LK/工具/主题/日志/搜索
                                        if (qEnvironmentVariableIsSet("MTKDL_UISELFTEST_DEEP")
                                            && !qEnvironmentVariable("MTKDL_UISELFTEST_FIX").isEmpty()) {
                                            selfTestDeep();
                                        } else {
                                            selfTestShots(0);
                                        }
                                    }, "catalog");
                                }, "gpt_backup");
                            }, "gpt_verify");
                        }, "flash");
                    }, "flash_plan");
                }, "backup_verify");
            }, "read_boot_a");
        }, "partitions_table");
    }, "connect");
}

void MainWindow::runUiSteps(const QList<UIStep> &steps, int idx, std::function<void()> finish)
{
    if (idx >= steps.size()) { if (finish) finish(); return; }
    UIStep step = steps.at(idx);
    step.act();
    waitFor(step.done, [this, steps, idx, finish, step] {
        selfTestResults << ("ui_" + step.name + "=1");
        runUiSteps(steps, idx + 1, finish);
    }, step.name);
}

// 深度 UI 测试：每一页的操作都通过按钮/处理函数走一遍（mock 盘 + 真实离线 fixtures）。
void MainWindow::selfTestDeep()
{
    selfTestDeepMode = true;
    const QString fix = qEnvironmentVariable("MTKDL_UISELFTEST_FIX");
    QList<UIStep> steps;

    // ---- 分区页：搜索 / 写 / 回读 / 擦 / 回读
    steps << UIStep{"part_search", [this] { navGo(1, navBtns[1]); partFilter->setText("boot"); },
                     [this] { return partTable->rowCount() == 2; }};
    steps << UIStep{"part_search_clear", [this] { partFilter->clear(); },
                     [this] { return partTable->rowCount() == 7; }};
    steps << UIStep{"part_write", [this, fix] {
                        partName->setText("boot_a");
                        partPath->setText(fix + "/write_boot.bin");
                        partWriteBtn->click();
                    }, [this] { return statusLab->text().contains("写入完成"); }};
    steps << UIStep{"part_write_readback", [this, fix] {
                        partPath->setText(fix + "/readback_boot.bin");
                        partReadBtn->click();
                    }, [fix] { QFile f(fix + "/readback_boot.bin"); if (!f.open(QIODevice::ReadOnly)) return false;
                               QByteArray d = f.readAll();
                               return d.size() == 32768 && d.at(0) == (char)0x77 && d.at(d.size() - 1) == (char)0x77; }};
    steps << UIStep{"part_erase", [this] {
                        partName->setText("nvram");
                        partPath->setText("");
                        partEraseBtn->click();
                    }, [this] { return statusLab->text().contains("已擦除"); }};
    steps << UIStep{"part_erase_readback", [this, fix] {
                        partPath->setText(fix + "/readback_nvram.bin");
                        partReadBtn->click();
                    }, [fix] { QFile f(fix + "/readback_nvram.bin"); if (!f.open(QIODevice::ReadOnly)) return false;
                               QByteArray d = f.readAll();
                               return d.size() == 16384 && d == QByteArray(16384, (char)0xFF); }};

    // ---- 备份页：恢复 / 勾选策略
    steps << UIStep{"backup_restore", [this] {
                        navGo(2, navBtns[2]);
                        bkDir->setText(selfTestDir + "/ui_backup");
                        bkRestoreBtn->click();
                    }, [this] { return bkStatus->text().contains("恢复完成"); }};
    steps << UIStep{"backup_check_counts", [this] {
                        setBkChecks(0); int c0 = bkSelected().size();
                        bkIncludeUserdata->setChecked(false); setBkChecks(1); int c1 = bkSelected().size();
                        setBkChecks(2); int c2 = bkSelected().size();
                        selfTestResults << QString("ui_bk_counts=%1/%2/%3").arg(c0).arg(c1).arg(c2);
                    }, [this] { return true; }};

    // ---- GPT 页：校验当前 / 校验备份 / 恢复 / 重建 / 再校验
    steps << UIStep{"gpt_verify_current", [this] { navGo(4, navBtns[4]); gptOut->clear(); gptVerifyBtn->click(); },
                     [this] { return gptOut->toPlainText().contains("GPT 校验通过"); }};
    steps << UIStep{"gpt_verify_dir", [this] {
                        gptDir->setText(selfTestDir + "/ui_gpt");
                        gptOut->clear(); gptVerifyDirBtn->click();
                    }, [this] { return gptOut->toPlainText().contains("备份 GPT 校验通过"); }};
    steps << UIStep{"gpt_restore", [this] { gptOut->clear(); gptRestoreBtn->click(); },
                     [this] { return gptOut->toPlainText().contains("GPT 已恢复"); }};
    steps << UIStep{"gpt_rebuild", [this, fix] {
                        gptOut->clear(); gptScatter->setText(fix + "/scatter.txt"); gptRebuildBtn->click();
                    }, [this] { return gptOut->toPlainText().contains("GPT 重建完成"); }};
    steps << UIStep{"gpt_verify_after", [this] { gptOut->clear(); gptVerifyBtn->click(); },
                     [this] { return gptOut->toPlainText().contains("GPT 校验通过"); }};

    // ---- super 页
    steps << UIStep{"super_info", [this, fix] { navGo(5, navBtns[5]); supImg->setText(fix + "/super.img"); supInfoBtn->click(); },
                     [this] { return supTable->rowCount() > 0; }};
    steps << UIStep{"super_extract", [this, fix] { supOut->setText(fix + "/super_out"); supExtractBtn->click(); },
                     [this] { return supStatus->text().contains("已解出"); }};
    steps << UIStep{"super_pack", [this, fix] {
                        supDef->setText(fix + "/super_def.json");
                        supFullota->setText(fix + "/FULL_OTA");
                        supPackBtn->click();
                    }, [this] { return supStatus->text().contains("合成完成"); }};

    // ---- payload 解包页
    steps << UIStep{"payload_info", [this, fix] { navGo(6, navBtns[6]); plPath->setText(fix + "/payload.bin"); plInfoBtn->click(); },
                     [this] { return plTable->rowCount() > 0; }};
    steps << UIStep{"payload_extract", [this, fix] { plOut->setText(fix + "/payload_out"); plExtractBtn->click(); },
                     [this] { return plStatus->text().contains("已解出"); }};

    // ---- LK 页
    steps << UIStep{"lk_analyze", [this, fix] { navGo(7, navBtns[7]); lkPath->setText(fix + "/lk.img"); lkAnalyzeBtn->click(); },
                     [this] { return lkTable->rowCount() > 0; }};
    steps << UIStep{"lk_patch", [this, fix] { lkOut->setText(fix + "/lk_patched.img"); lkPatchBtn->click(); },
                     [this] { return lkStatus->text().contains("已生成"); }};

    // ---- 工具页
    steps << UIStep{"tool_restart", [this] { navGo(8, navBtns[8]); doRestart("fastboot", "FASTBOOT"); },
                     [this] { return statusLab->text().contains("已发送重启"); }};
    steps << UIStep{"tool_gettargetconfig", [this] { runToolCmd("gettargetconfig", {"gettargetconfig"}); },
                     [this] { return statusLab->text().contains("gettargetconfig 完成"); }};
    steps << UIStep{"tool_vbmeta", [this] { runToolCmd("vbmeta 1", {"da", "vbmeta", "1"}, true); },
                     [this] { return statusLab->text().contains("vbmeta 1 完成"); }};
    steps << UIStep{"tool_seccfg", [this] { runToolCmd("BL 解锁", {"da", "seccfg", "unlock"}, true); },
                     [this] { return statusLab->text().contains("BL 解锁 完成"); }};
    steps << UIStep{"tool_rpmb_read", [this, fix] { runToolCmd("RPMB 读取", {"da", "rpmb", "r", fix + "/rpmb.bin"}); },
                     [this] { return statusLab->text().contains("RPMB 读取 完成"); }};
    steps << UIStep{"tool_preloader_read", [this, fix] { runToolCmd("Preloader 读取", {"r", "preloader", fix + "/preloader.bin"}); },
                     [this] { return statusLab->text().contains("Preloader 读取 完成"); }};
    steps << UIStep{"tool_ro", [this, fix] { runToolCmd("ro 0x0", {"ro", "0x0", "0x1000", fix + "/ro.bin"}); },
                     [this] { return statusLab->text().contains("ro 0x0 完成"); }};
    steps << UIStep{"tool_wo", [this, fix] { runToolCmd("wo 0x60000", {"wo", "0x60000", "0x1000", fix + "/ro.bin"}, true); },
                     [this] { return statusLab->text().contains("wo 0x60000 完成"); }};
    steps << UIStep{"fastboot_devices", [this] { doFastboot("devices"); },
                     [this] { return statusLab->text().contains("fastboot devices 完成"); }};
    steps << UIStep{"cmd_run", [this] { navGo(0, navBtns[0]); cmdEdit->setText("printgpt"); cmdRunBtn->click(); },
                     [this] { return statusLab->text().contains("命令完成"); }};

    // ---- 设置 / 日志 / 大全
    steps << UIStep{"theme_light", [this] { navGo(11, navBtns[11]); themeBox->setCurrentIndex(1); },
                     [this] { return lightTheme; }};
    steps << UIStep{"theme_dark", [this] { themeBox->setCurrentIndex(0); },
                     [this] { return !lightTheme; }};
    steps << UIStep{"log_copy", [this] { navGo(10, navBtns[10]); copyLogs(); },
                     [this] { return statusLab->text().contains("已复制全部日志"); }};
    // 详细弹窗（液态展开）：打开 → 检查 activeModalWidget → 关掉
    steps << UIStep{"detail_modal", [this] { navGo(0, navBtns[0]); detailTrigger = nullptr; openDetail(0); },
                     [this] { return QApplication::activeModalWidget() != nullptr; }};
    steps << UIStep{"detail_close", [this] {
                        if (auto *mw = QApplication::activeModalWidget()) mw->close();
                    }, [this] { return QApplication::activeModalWidget() == nullptr; }};
    steps << UIStep{"catalog_search", [this] { navGo(9, navBtns[9]); catSearch->setText("erase"); },
                     [this] { return catList->count() > 0 && catList->count() < 95; }};
    steps << UIStep{"catalog_search_clear", [this] { catSearch->clear(); },
                     [this] { return catList->count() == 95; }};

    runUiSteps(steps, 0, [this] { selfTestShots(0); });
}

void MainWindow::selfTestShots(int i)
{
    if (i >= stack->count()) {
        if (connected && disconnectBtn) {
            selfTestDeepMode = true;
            disconnectBtn->click();
            waitFor([this] { return !connected; }, [this] {
                selfTestResults << "ui_disconnect=1";
                finishSelfTest();
            }, "disconnect");
        } else {
            finishSelfTest();
        }
        return;
    }
    navGo(i, navBtns[i]);
    QTimer::singleShot(900, this, [this, i] {
        QString name = (i == 0) ? "/ui_connect.png" : QString("/ui_page_%1.png").arg(i);
        grab().save(selfTestDir + name);
        ++selfTestShotCount;
        selfTestShots(i + 1);
    });
}

void MainWindow::finishSelfTest()
{
    selfTestResults << QString("shots=%1").arg(selfTestShotCount);
    bool failed = false;
    for (const QString &l : selfTestResults) if (l.startsWith("TIMEOUT")) failed = true;
    selfTestResults << QString("result=%1").arg(failed ? "FAIL" : "PASS");
    QFile f(selfTestDir + "/ui_selftest.txt");
    if (f.open(QIODevice::WriteOnly)) {
        f.write((selfTestResults.join("\n") + "\n").toUtf8());
        if (!checksLab->text().isEmpty()) f.write(("\n" + checksLab->text() + "\n").toUtf8());
        f.close();
    }
    QTimer::singleShot(120, qApp, [failed] { qApp->exit(failed ? 1 : 0); });
}

// ========================================================================= main
static QString findProjectRoot(const QString &appDir)
{
    QStringList cands;
    QString env = qEnvironmentVariable("MTKDL_ROOT");
    if (!env.isEmpty()) cands << env;
    cands << QDir::cleanPath(appDir + "/../..") << appDir
          << QDir::cleanPath(appDir + "/..") << QDir::currentPath();
    for (const QString &c : cands) {
        if (!c.isEmpty() && QFile::exists(QDir(c).filePath("backend/server.py")))
            return QDir::cleanPath(c);
    }
    return QString();
}

static QString findPython(const QString &root, const QString &appDir)
{
    QString env = qEnvironmentVariable("MTKDL_PYTHON");
    if (!env.isEmpty()) return env;
    // 配置：exe 旁 / 项目根 / _data 下的 mtkdl.ini —— 一行 python=<路径>（可为相对 ini 的路径）
    QStringList cfgs = {QDir(appDir).filePath("mtkdl.ini"),
                        QDir(root).filePath("mtkdl.ini"),
                        QDir(root).filePath("_data/mtkdl.ini")};
    for (const QString &cf : cfgs) {
        QFile f(cf);
        if (!f.open(QIODevice::ReadOnly | QIODevice::Text)) continue;
        const QStringList lines = QString::fromUtf8(f.readAll()).split('\n');
        f.close();
        for (QString ln : lines) {
            ln = ln.trimmed();
            if (ln.startsWith("#") || ln.startsWith(";") || !ln.startsWith("python=")) continue;
            QString v = ln.mid(7).trimmed().remove('"');
            if (v.isEmpty()) continue;
            if (QFileInfo(v).isRelative()) v = QDir(QFileInfo(cf).absolutePath()).absoluteFilePath(v);
            v = QDir::cleanPath(v);
            if (QFile::exists(v)) return v;
        }
    }
    QStringList cands = {
        QDir(root).filePath(".venv/Scripts/python.exe"),
        QDir(root).filePath("runtime/python.exe"),
        QDir(appDir).filePath("python.exe"),
        QDir::cleanPath(QDir(root).filePath("../MTK DeepLoader/.venv/Scripts/python.exe")),
    };
    for (const QString &c : cands) if (QFile::exists(c)) return QDir::cleanPath(c);
    return QStringLiteral("python");
}

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    app.setApplicationName("MTKDeepLoaderNext");
    const QString appDir = QCoreApplication::applicationDirPath();
    QString root = findProjectRoot(appDir);
    if (root.isEmpty()) {
        QMessageBox::critical(nullptr, "MTK DeepLoader Next",
            "找不到 backend/server.py。\n\n请把 exe 留在 <项目>\\ui\\release\\ 下运行，"
            "或设置环境变量 MTKDL_ROOT 指向项目根目录。");
        return 2;
    }
    QString python = findPython(root, appDir);
    QString server = QDir(root).filePath("backend/server.py");
    MainWindow w(python, server);
    w.show();
    return app.exec();
}

#include "main.moc"
