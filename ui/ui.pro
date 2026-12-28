QT += widgets
CONFIG += c++17 release
TARGET = MTKDeepLoaderNext
SOURCES += webhost.cpp
RC_FILE += app.rc
INCLUDEPATH += ../_webview2/sdk/build/native/include
LIBS += -lole32 -loleaut32 -luuid -lshell32 -luser32 -ladvapi32
