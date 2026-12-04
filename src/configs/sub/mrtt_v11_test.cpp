#include "include/configs/outbounds/mrtt.h"
#include "include/global/Configs.hpp"
#include "include/database/DatabaseManager.h"
#include <QDebug>
#include <QJsonArray>
#include <QJsonDocument>
#include <QScopeGuard>
#include <QTemporaryDir>
#include <QUrl>

int TestMrttV11() {
    qInstallMessageHandler(nullptr);
    SetUserLogSink([](const QString &message) { qWarning().noquote() << message; });
    const auto restoreLogger = qScopeGuard([] { SetUserLogSink(nullptr); });
    qInfo() << "MRTT 1.1 self-test: creating isolated database";
    QTemporaryDir fixture;
    if (!fixture.isValid()) return 1;
    Configs::SetBasePath(fixture.path());
    auto *previous = Configs::dataManager;
    Configs::initDB(fixture.filePath("rawline.db").toStdString());
    const auto restore = qScopeGuard([&] { delete Configs::dataManager; Configs::dataManager = previous; });
    qInfo() << "MRTT 1.1 self-test: database initialized";
    int failures = 0;
    const auto check = [&](bool value, const char *message) {
        if (value) qInfo() << "PASS:" << message;
        else { qCritical() << "FAIL:" << message; ++failures; }
    };
    const auto encode = [](const QString &value) { return QString::fromLatin1(QUrl::toPercentEncoding(value)); };
    const QJsonObject access{{"pin", "sha256/" + QString::fromLatin1(QByteArray(32, 'x').toBase64())}, {"dns", "t.example.test"}, {"dk", "0123456789abcdef0123456789abcdef"}, {"prov", "vk"}};
    qInfo() << "MRTT 1.1 self-test: encoding official server link";
    const auto link = Configs::mrtt::SharePayload("connect?v=2&name=Test+MRTT&host=192.0.2.1&peer=56010&password=fixture&workers=9&sa=" +
        encode(QString::fromUtf8(QJsonDocument(access).toJson(QJsonDocument::Compact))), true);
    Configs::mrtt modern, restored;
    check(modern.ParseFromLink(link), "MRTT 1.1 official server link import");
    check(modern.protocolVersion == "1.1" && modern.serverAccess == access && modern.hashes.isEmpty() && modern.workers == 9 && modern.name == "Test MRTT",
        "MRTT 1.1 imports binding without a personal VK session or legacy hashes");
    check(restored.ParseFromLink(modern.ExportToLink()) && restored.serverAccess == access && restored.password == "fixture" && restored.protocolVersion == "1.1",
        "MRTT 1.1 sharing retains MDTT, TLS pin and protocol version");
    check(restored.ParseFromJson(modern.ExportToJson()) && restored.serverAccess == access && restored.protocolVersion == "1.1",
        "MRTT 1.1 survives local database serialization");
    check(modern.Prepare().isEmpty(), "MRTT 1.1 packaged helpers and bridge prepare successfully");
    const auto config = QJsonDocument::fromJson(modern.extraCoreConf.toUtf8()).object();
    check(config["mrtt_version"] == "1.1" && config["server_access"].toObject() == access && !config.contains("vk_access_token") &&
        !config["socks_user"].toString().isEmpty(), "MRTT 1.1 hands the binding to an authenticated local SOCKS bridge");
    const QJsonObject binding{{"provider", "vk"}, {"peer", "192.0.2.1:56010"}, {"url", "https://192.0.2.1:56002/api/turn-binding"},
        {"grant", QString::fromLatin1(QByteArray(32, 'g').toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals))},
        {"workers", 9}, {"pin", access["pin"]}, {"dns", access["dns"]}, {"dk", access["dk"]}};
    const QJsonObject bindings{{"selected", "vk"}, {"bindings", QJsonArray{binding}}};
    const auto v3 = Configs::mrtt::SharePayload("connect?v=3&host=192.0.2.1&peer=56010&password=fixture&binding=" +
        encode(QString::fromUtf8(QJsonDocument(bindings).toJson(QJsonDocument::Compact))), true);
    check(restored.ParseFromLink(v3) && restored.turnBinding == bindings && restored.protocolVersion == "1.1", "MRTT v3 explicit grant link import");
    restored.StripCredentials();
    check(restored.password.isEmpty() && restored.turnBinding.isEmpty() && restored.serverAccess.isEmpty(), "Stripping credentials also removes MDTT keys and grants");
    Configs::mrtt legacy;
    check(legacy.ParseFromJson({{"type", "mrtt"}, {"server", "192.0.2.1"}, {"server_port", 56000}, {"password", "fixture"},
        {"hashes", QJsonArray{"aaaaaaaaaaaaaaaa"}}}) && legacy.protocolVersion == "1.0", "Existing stored MRTT profiles remain on the legacy protocol");
    qInfo() << "MRTT 1.1 import and packaged bridge tests:" << failures << "failure(s)";
    return failures == 0 ? 0 : 1;
}
