import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const target = process.argv[2] || 'all';
const cwd = process.cwd();
const requirePush = ['1', 'true', 'yes'].includes(String(process.env.REQUIRE_NATIVE_PUSH || '').toLowerCase());

function installAndroidLauncherArtwork(manifestPath) {
  const source = path.resolve(cwd, '..', 'newappicon.png');
  if (!fs.existsSync(source)) throw new Error(`Approved Android app icon source not found: ${source}`);
  const cleaned = path.join(cwd, '.publisher-appicon-clean.png');
  const cleaner = path.join(cwd, 'scripts', 'prepare-app-icon.py');
  execFileSync('python3', [cleaner, source, cleaned, '--background', '#00142F'], { stdio: 'inherit' });
  const launcherDir = path.join(cwd, 'android', 'app', 'src', 'main', 'res', 'drawable-nodpi');
  const launcherPath = path.join(launcherDir, 'launcher_icon.png');
  fs.mkdirSync(launcherDir, { recursive: true });
  fs.copyFileSync(cleaned, launcherPath);
  console.log(`Installed cleaned Android launcher icon from ${source}.`);

  let xml = fs.readFileSync(manifestPath, 'utf8');
  if (!/<application\b/.test(xml)) throw new Error('AndroidManifest.xml has no <application> element.');
  xml = /android:icon="[^"]+"/.test(xml)
    ? xml.replace(/android:icon="[^"]+"/, 'android:icon="@drawable/launcher_icon"')
    : xml.replace(/<application\b/, '<application android:icon="@drawable/launcher_icon"');
  xml = /android:roundIcon="[^"]+"/.test(xml)
    ? xml.replace(/android:roundIcon="[^"]+"/, 'android:roundIcon="@drawable/launcher_icon"')
    : xml.replace(/<application\b/, '<application android:roundIcon="@drawable/launcher_icon"');
  fs.writeFileSync(manifestPath, xml);
}

function installGoogleServices() {
  if (process.env.APP_ENV === 'staging' && !requirePush) return;
  const targetPath = path.join(cwd, 'android', 'app', 'google-services.json');
  const encoded = String(process.env.GOOGLE_SERVICES_JSON_BASE64 || '').trim();
  const raw = String(process.env.GOOGLE_SERVICES_JSON || '').trim();
  const checkedIn = path.join(cwd, 'firebase', 'google-services.json');
  if (encoded) {
    fs.writeFileSync(targetPath, Buffer.from(encoded, 'base64'));
  } else if (raw) {
    fs.writeFileSync(targetPath, raw);
  } else if (fs.existsSync(checkedIn)) {
    fs.copyFileSync(checkedIn, targetPath);
  }
  if (requirePush && !fs.existsSync(targetPath)) {
    throw new Error('Native Android push requires GOOGLE_SERVICES_JSON_BASE64, GOOGLE_SERVICES_JSON, or firebase/google-services.json.');
  }
  if (fs.existsSync(targetPath)) console.log('Firebase google-services.json installed for Android push.');
}

function installAndroidNotificationBranding(manifestPath) {
  const assetsDir = path.join(cwd, 'native-assets', 'android');
  const soundSource = path.join(assetsDir, 'solution_signature.wav');
  const iconSource = path.join(assetsDir, 'ic_stat_aplus.xml');
  if (!fs.existsSync(soundSource)) throw new Error(`Android notification sound source not found: ${soundSource}`);
  if (!fs.existsSync(iconSource)) throw new Error(`Android notification icon source not found: ${iconSource}`);

  const resDir = path.join(cwd, 'android', 'app', 'src', 'main', 'res');
  const rawDir = path.join(resDir, 'raw');
  const drawableDir = path.join(resDir, 'drawable');
  fs.mkdirSync(rawDir, { recursive: true });
  fs.mkdirSync(drawableDir, { recursive: true });
  fs.copyFileSync(soundSource, path.join(rawDir, 'solution_signature.wav'));
  fs.copyFileSync(iconSource, path.join(drawableDir, 'ic_stat_aplus.xml'));

  let xml = fs.readFileSync(manifestPath, 'utf8');
  const iconMeta = '        <meta-data android:name="com.google.firebase.messaging.default_notification_icon" android:resource="@drawable/ic_stat_aplus" />';
  const channelMeta = '        <meta-data android:name="com.google.firebase.messaging.default_notification_channel_id" android:value="aplus_updates_signature_v1" />';
  if (!xml.includes('com.google.firebase.messaging.default_notification_icon')) {
    xml = xml.replace(/<application\b[^>]*>/, (match) => `${match}\n${iconMeta}`);
  }
  if (!xml.includes('com.google.firebase.messaging.default_notification_channel_id')) {
    xml = xml.replace(/<application\b[^>]*>/, (match) => `${match}\n${channelMeta}`);
  }
  fs.writeFileSync(manifestPath, xml);
  console.log('Installed Android A+ notification icon and Signature Motif sound.');
}

function patchAndroid() {
  const manifestPath = path.join(cwd, 'android', 'app', 'src', 'main', 'AndroidManifest.xml');
  if (!fs.existsSync(manifestPath)) {
    if (target === 'android') throw new Error(`AndroidManifest.xml not found: ${manifestPath}`);
    return;
  }

  let xml = fs.readFileSync(manifestPath, 'utf8');
  const permissions = [
    'android.permission.ACCESS_COARSE_LOCATION',
    'android.permission.ACCESS_FINE_LOCATION',
    'android.permission.POST_NOTIFICATIONS',
  ];
  for (const permission of permissions) {
    if (!xml.includes(`android:name="${permission}"`)) {
      xml = xml.replace(/<application\b/, `    <uses-permission android:name="${permission}" />\n\n    <application`);
    }
  }
  xml = xml.replace(/\s*<uses-permission android:name="android\.permission\.ACCESS_BACKGROUND_LOCATION"\s*\/>\s*/g, '\n');
  fs.writeFileSync(manifestPath, xml);

  const variablesPath = path.join(cwd, 'android', 'variables.gradle');
  if (!fs.existsSync(variablesPath)) throw new Error(`variables.gradle not found: ${variablesPath}`);
  let variables = fs.readFileSync(variablesPath, 'utf8');
  variables = variables
    .replace(/compileSdkVersion\s*=\s*\d+/, 'compileSdkVersion = 36')
    .replace(/targetSdkVersion\s*=\s*\d+/, 'targetSdkVersion = 36');
  if (!/compileSdkVersion\s*=\s*36/.test(variables) || !/targetSdkVersion\s*=\s*36/.test(variables)) {
    throw new Error('Could not enforce Android compileSdkVersion/targetSdkVersion 36.');
  }
  fs.writeFileSync(variablesPath, variables);
  installGoogleServices();
  installAndroidLauncherArtwork(manifestPath);
  installAndroidNotificationBranding(manifestPath);
  console.log('Prepared Android API 36, foreground location, native push permissions and notification branding.');
}

function ensurePlistKey(plist, key, value) {
  if (plist.includes(`<key>${key}</key>`)) return plist;
  return plist.replace(/<\/dict>\s*<\/plist>/, `\t<key>${key}</key>\n\t<string>${value}</string>\n</dict>\n</plist>`);
}

function ensurePlistBooleanKey(plist, key, value) {
  if (plist.includes(`<key>${key}</key>`)) return plist;
  return plist.replace(/<\/dict>\s*<\/plist>/, `\t<key>${key}</key>\n\t<${value ? 'true' : 'false'}/>\n</dict>\n</plist>`);
}

function patchIosPush() {
  const appDir = path.join(cwd, 'ios', 'App', 'App');
  const entitlementsPath = path.join(appDir, 'App.entitlements');
  fs.writeFileSync(entitlementsPath, `<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n\t<key>aps-environment</key>\n\t<string>production</string>\n</dict>\n</plist>\n`);

  const pbxPath = path.join(cwd, 'ios', 'App', 'App.xcodeproj', 'project.pbxproj');
  if (!fs.existsSync(pbxPath)) throw new Error(`Xcode project not found: ${pbxPath}`);
  let pbx = fs.readFileSync(pbxPath, 'utf8');
  if (!pbx.includes('CODE_SIGN_ENTITLEMENTS = App/App.entitlements;')) {
    pbx = pbx.replace(/(PRODUCT_BUNDLE_IDENTIFIER = de\.aplussolution\.workforce;)/g, 'CODE_SIGN_ENTITLEMENTS = App/App.entitlements;\n\t\t\t\t$1');
  }
  if (!pbx.includes('CODE_SIGN_ENTITLEMENTS = App/App.entitlements;')) {
    throw new Error('Could not attach App.entitlements to the Xcode target.');
  }
  fs.writeFileSync(pbxPath, pbx);

  const delegatePath = path.join(appDir, 'AppDelegate.swift');
  if (!fs.existsSync(delegatePath)) throw new Error(`AppDelegate.swift not found: ${delegatePath}`);
  let delegate = fs.readFileSync(delegatePath, 'utf8');
  if (!delegate.includes('capacitorDidRegisterForRemoteNotifications')) {
    const insertion = `\n    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {\n        NotificationCenter.default.post(name: .capacitorDidRegisterForRemoteNotifications, object: deviceToken)\n    }\n\n    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {\n        NotificationCenter.default.post(name: .capacitorDidFailToRegisterForRemoteNotifications, object: error)\n    }\n`;
    const marker = delegate.lastIndexOf('\n}');
    if (marker < 0) throw new Error('Could not patch AppDelegate for APNs callbacks.');
    delegate = `${delegate.slice(0, marker)}${insertion}${delegate.slice(marker)}`;
  }
  fs.writeFileSync(delegatePath, delegate);
  console.log('Prepared iOS Push Notifications entitlement and APNs callbacks.');
}

function patchIosFilePrivacy() {
  const appDir = path.join(cwd, 'ios', 'App', 'App');
  const privacyPath = path.join(appDir, 'PrivacyInfo.xcprivacy');
  execFileSync('python3', ['-c', `
import os, plistlib, sys
p = sys.argv[1]
data = plistlib.load(open(p, 'rb')) if os.path.exists(p) else {}
entries = data.setdefault('NSPrivacyAccessedAPITypes', [])
category = 'NSPrivacyAccessedAPICategoryFileTimestamp'
entry = next((item for item in entries if item.get('NSPrivacyAccessedAPIType') == category), None)
if entry is None:
    entry = {'NSPrivacyAccessedAPIType': category, 'NSPrivacyAccessedAPITypeReasons': []}
    entries.append(entry)
reasons = entry.setdefault('NSPrivacyAccessedAPITypeReasons', [])
if 'C617.1' not in reasons:
    reasons.append('C617.1')
with open(p, 'wb') as output:
    plistlib.dump(data, output)
`, privacyPath]);
  const pbxPath = path.join(cwd, 'ios', 'App', 'App.xcodeproj', 'project.pbxproj');
  let pbx = fs.readFileSync(pbxPath, 'utf8');
  if (!pbx.includes('PrivacyInfo.xcprivacy in Resources')) {
    pbx = pbx.replace('/* Begin PBXBuildFile section */', '/* Begin PBXBuildFile section */\n\t\tA90100000000000000000001 /* PrivacyInfo.xcprivacy in Resources */ = {isa = PBXBuildFile; fileRef = A90100000000000000000002; };');
    pbx = pbx.replace('/* Begin PBXFileReference section */', '/* Begin PBXFileReference section */\n\t\tA90100000000000000000002 /* PrivacyInfo.xcprivacy */ = {isa = PBXFileReference; lastKnownFileType = text.xml; path = App/PrivacyInfo.xcprivacy; sourceTree = SOURCE_ROOT; };');
    pbx = pbx.replace(/(isa = PBXResourcesBuildPhase;[\s\S]*?files = \()/, '$1\n\t\t\t\tA90100000000000000000001 /* PrivacyInfo.xcprivacy in Resources */,');
    if ((pbx.match(/A90100000000000000000001/g) || []).length !== 2) throw new Error('Could not attach PDF filesystem privacy manifest.');
    fs.writeFileSync(pbxPath, pbx);
  }
}


function patchIosCalendarSubscription() {
  const appDir = path.join(cwd, 'ios', 'App', 'App');
  const delegatePath = path.join(appDir, 'AppDelegate.swift');
  const storyboardPath = path.join(appDir, 'Base.lproj', 'Main.storyboard');
  if (!fs.existsSync(delegatePath) || !fs.existsSync(storyboardPath)) {
    throw new Error('iOS native calendar bridge needs generated AppDelegate.swift and Main.storyboard.');
  }

  // AppDelegate.swift already belongs to the generated Xcode App target.
  // Embedding the plugin here avoids an unreferenced Swift file in pbxproj.
  const swift = String.raw`

// Open the secure calendar subscription setup page in Safari, allowing a user
// gesture to initiate the webcal subscription. Legacy webcal is also accepted.
@objc(APlusCalendarSubscriptionPlugin)
class APlusCalendarSubscriptionPlugin: CAPPlugin, CAPBridgedPlugin {
    let identifier = "APlusCalendarSubscriptionPlugin"
    let jsName = "APlusCalendarSubscription"
    let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "open", returnType: CAPPluginReturnPromise)
    ]

    @objc func open(_ call: CAPPluginCall) {
        guard let value = call.getString("url"),
              let url = URL(string: value),
              let scheme = url.scheme?.lowercased(),
              let host = url.host?.lowercased(),
              host == "app.aplus-solution.de",
              url.user == nil, url.password == nil, url.port == nil,
              url.fragment == nil,
              ((scheme == "https" && url.path.hasPrefix("/calendar/subscribe/") && url.query == nil)
               || (scheme == "webcal" && url.path.hasPrefix("/calendar/") && url.path.hasSuffix(".ics"))) else {
            call.reject("Ungültiger Kalenderlink.")
            return
        }
        DispatchQueue.main.async {
            UIApplication.shared.open(url, options: [:]) { opened in
                if opened {
                    call.resolve()
                } else {
                    call.reject("Apple Kalender konnte das Kalenderabo nicht öffnen.")
                }
            }
        }
    }
}

open class APlusBridgeViewController: CAPBridgeViewController {
    override open func capacitorDidLoad() {
        super.capacitorDidLoad()
        bridge?.registerPluginInstance(APlusCalendarSubscriptionPlugin())
        // Do not let iOS retain a magnified, horizontally clipped worker schedule.
        // Normal page scrolling and the calendar's week swipe remain available.
        webView?.scrollView.pinchGestureRecognizer?.isEnabled = false
    }
}
`;
  let delegate = fs.readFileSync(delegatePath, 'utf8');
  if (!delegate.includes('class APlusCalendarSubscriptionPlugin')) {
    if (!delegate.includes('import Capacitor')) {
      delegate = 'import Capacitor\n' + delegate;
    }
    fs.writeFileSync(delegatePath, delegate + swift);
  }

  let storyboard = fs.readFileSync(storyboardPath, 'utf8');
  const nativeController = /<viewController\b[^>]*customClass="CAPBridgeViewController"[^>]*>/;
  if (!nativeController.test(storyboard) && !storyboard.includes('customClass="APlusBridgeViewController"')) {
    throw new Error('Generated iOS storyboard has no Capacitor bridge view controller.');
  }
  storyboard = storyboard.replace(nativeController, (tag) => {
    const custom = tag.replace('customClass="CAPBridgeViewController"', 'customClass="APlusBridgeViewController"');
    if (/customModule="[^"]*"/.test(custom)) {
      return custom.replace(/customModule="[^"]*"/, 'customModule="App"');
    }
    return custom.replace(/>$/, ' customModule="App" customModuleProvider="target">');
  });
  fs.writeFileSync(storyboardPath, storyboard);
  console.log('Registered native iOS webcal subscription handler.');
}

function patchIos() {
  const plistPath = path.join(cwd, 'ios', 'App', 'App', 'Info.plist');
  if (!fs.existsSync(plistPath)) {
    if (target === 'ios') throw new Error(`Info.plist not found: ${plistPath}`);
    return;
  }
  let plist = fs.readFileSync(plistPath, 'utf8');
  plist = ensurePlistKey(plist, 'NSLocationWhenInUseUsageDescription', 'Der Standort wird nur beim Ein- und Ausstempeln erfasst, um den vorgesehenen Einsatzort zu prüfen. Es findet keine Hintergrundortung statt.');
  // Apple validates binaries against sensitive APIs referenced by bundled SDKs as
  // well as APIs called directly by the app. Capacitor's location stack can make
  // the Always/When-In-Use purpose key mandatory even though A+ Solution only
  // requests foreground location. Keep the text explicit so App Review and users
  // understand that no background tracking is performed.
  plist = ensurePlistKey(plist, 'NSLocationAlwaysAndWhenInUseUsageDescription', 'Diese Standortberechtigung wird technisch für die Standortfunktion benötigt. A+ Solution verwendet den Standort ausschließlich beim Ein- und Ausstempeln im Vordergrund, um den vorgesehenen Einsatzort zu prüfen. Eine Hintergrundortung findet nicht statt.');
  plist = ensurePlistBooleanKey(plist, 'ITSAppUsesNonExemptEncryption', false);
  plist = ensurePlistBooleanKey(plist, 'UIFileSharingEnabled', true);
  plist = ensurePlistBooleanKey(plist, 'LSSupportsOpeningDocumentsInPlace', true);
  fs.writeFileSync(plistPath, plist);
  if (process.env.APP_ENV !== 'staging' || requirePush) patchIosPush();
  patchIosCalendarSubscription();
  patchIosFilePrivacy();
  console.log('Prepared iOS foreground-location purpose strings, export compliance and native push.');
}

if (target === 'android' || target === 'all') patchAndroid();
if (target === 'ios' || target === 'all') patchIos();
