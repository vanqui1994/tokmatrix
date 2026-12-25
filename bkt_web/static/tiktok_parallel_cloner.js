/**
 * TikTok Auto Cloner cho Android (AutoJs6 / AutoX.js / Auto.js) — Không cần cắm cáp, không cần Root.
 *
 * Ho tro tu dong nhan dien:
 * - Parallel Space (LBE Tech: com.lbe.parallel.intl / lite / pro)
 * - Multi Parallel (multi.parallel.dualspace.cloner / excelliance) -> nhan ban nhieu ban 1..N song song
 * - Clone App / Super Clone / Dual Space (pengyou / polestar / ludashi) -> nhan ban 1..N
 *
 * Cu phap ES5 thuan (an toan 100% tren Mozilla Rhino va Node.js).
 */

var CLONER_PROFILES = [
    {
        kind: "multi_parallel",
        name: "Multi Parallel",
        packages: [
            "multi.parallel.dualspace.cloner",
            "com.excelliance.multiaccounts",
            "com.excelliance.dualaid"
        ],
        maxPerApp: 99,
        supportsRename: true
    },
    {
        kind: "lbe_parallel",
        name: "Parallel Space (LBE)",
        packages: [
            "com.lbe.parallel.intl",
            "com.parallel.space.pro",
            "com.parallel.space.lite"
        ],
        maxPerApp: 1,
        supportsRename: false
    },
    {
        kind: "clone_app",
        name: "Clone App / Super Clone",
        packages: [
            "com.pengyou.cloneapp",
            "com.polestar.super.clone",
            "com.ludashi.dualspace",
            "com.ludashi.superboost"
        ],
        maxPerApp: 99,
        supportsRename: true
    }
];

var TIKTOK_PACKAGES = [
    "com.zhiliaoapp.musically",
    "com.ss.android.ugc.trill",
    "com.zhiliaoapp.musically.go"
];

var CAPTCHA_PATTERNS = [
    /verify\s+to\s+continue/i,
    /drag\s+the\s+slider/i,
    /slide\s+to\s+complete/i,
    /select\s+2\s+objects/i,
    /fit\s+the\s+puzzle/i,
    /k[eé]o\s+thanh\s+tr[uư][oợ]t/i,
    /x[aá]c\s+minh\s+[dđ][eể]\s+ti[eế]p\s+t[uụ]c/i,
    /ch[oọ]n\s+2\s+[dđ][oố]i\s+t[uư][oợ]ng/i,
    /captcha/i
];

var POPUP_ACTION_RULES = [
    { action: "allow_permission", re: /^(while\s+using\s+the\s+app|trong\s+khi\s+d[uù]ng\s+[uứ]ng\s+d[uụ]ng|ch[iỉ]\s+l[aầ]n\s+n[aà]y|only\s+this\s+time)$/i },
    { action: "allow_permission", re: /^(allow|cho\s+ph[eé]p|allow\s+all|cho\s+ph[eé]p\s+t[aấ]t\s+c[aả])$/i },
    { action: "onboarding_next", re: /^(continue|ti[eế]p\s+t[uụ]c|agree\s+and\s+continue|[dđ][oồ]ng\s+[yý]\s+v[aà]\s+ti[eế]p\s+t[uụ]c)$/i },
    { action: "onboarding_start", re: /^(start|b[aắ]t\s+[dđ][aầ]u|get\s+started|accept|[dđ][oồ]ng\s+[yý]|got\s+it|[dđ][aã]\s+hi[eể]u|ok)$/i },
    { action: "shortcut_add", re: /^(add\s+automatically|t[uự]\s+[dđ][oộ]ng\s+th[eê]m|add|th[eê]m)$/i },
    { action: "dismiss_ad", re: /^(close|close\s+ad|skip|skip\s+ad|b[oỏ]\s+qua|[dđ][oó]ng|no\s+thanks|kh[oô]ng,\s*c[aả]m\s+[oơ]n|later|[dđ][eể]\s+sau)$/i }
];

function detectClonerProfile(pkgName) {
    var p = String(pkgName || "").toLowerCase().trim();
    if (!p) {
        return null;
    }
    var i, j, prof;
    for (i = 0; i < CLONER_PROFILES.length; i++) {
        prof = CLONER_PROFILES[i];
        for (j = 0; j < prof.packages.length; j++) {
            if (prof.packages[j] === p) {
                return {
                    kind: prof.kind,
                    name: prof.name,
                    pkg: p,
                    maxPerApp: prof.maxPerApp,
                    supportsRename: prof.supportsRename
                };
            }
        }
    }
    if (/(parallel|clone|dual|multi|space)/i.test(p)) {
        return {
            kind: "clone_app",
            name: "Custom Cloner (" + p + ")",
            pkg: p,
            maxPerApp: 99,
            supportsRename: true
        };
    }
    return null;
}

function planCloneCount(profile, requestedCount) {
    var req = parseInt(requestedCount, 10);
    if (isNaN(req) || req < 1) {
        req = 1;
    }
    var cap = profile && profile.maxPerApp ? profile.maxPerApp : 99;
    var effective = req > cap ? cap : req;
    var warning = "";
    if (profile && profile.kind === "lbe_parallel" && req > 1) {
        warning = "Parallel Space (LBE) chi cho tao toi da 1 ban clone/app. De tao " + req + " ban TikTok chay song song, hay cai Multi Parallel hoac Clone App.";
    }
    return {
        requested: req,
        effective: effective,
        clamped: effective !== req,
        warning: warning
    };
}

function buildCloneLabel(prefix, index) {
    var base = String(prefix || "TikTok #").trim();
    if (!base) {
        base = "TikTok #";
    }
    if (base.charAt(base.length - 1) === "#") {
        return base + String(index);
    }
    return base + " " + String(index);
}

function hasCaptchaText(textBlob) {
    var s = String(textBlob || "");
    if (!s) {
        return false;
    }
    var i;
    for (i = 0; i < CAPTCHA_PATTERNS.length; i++) {
        if (CAPTCHA_PATTERNS[i].test(s)) {
            return true;
        }
    }
    return false;
}

function matchPopupAction(label) {
    var s = String(label || "").trim();
    if (!s || s.length > 48) {
        return "";
    }
    var i;
    for (i = 0; i < POPUP_ACTION_RULES.length; i++) {
        if (POPUP_ACTION_RULES[i].re.test(s)) {
            return POPUP_ACTION_RULES[i].action;
        }
    }
    return "";
}

// =========================================================================
// PHAN CHAY TRUC TIEP TREN ANDROID (AutoJs6 / AutoX.js / Auto.js)
// =========================================================================

function logMsg(msg) {
    try {
        toastLog("[TikTokCloner] " + msg);
    } catch (e) {
        console.log("[TikTokCloner] " + msg);
    }
}

function getInstalledPackagesSafe() {
    var out = [];
    try {
        var pm = context.getPackageManager();
        var list = pm.getInstalledPackages(0);
        var i;
        for (i = 0; i < list.size(); i++) {
            out.push(String(list.get(i).packageName));
        }
    } catch (e) {
        logMsg("Khong doc duoc danh sach goi: " + e);
    }
    return out;
}

function findInstalledCloners() {
    var installed = getInstalledPackagesSafe();
    var found = [];
    var seen = {};
    var i, p, prof;
    for (i = 0; i < installed.length; i++) {
        p = installed[i];
        prof = detectClonerProfile(p);
        if (prof && !seen[p]) {
            // Bo qua goi phu 64Bit Support khong phai app chinh
            if (/arm64|support|64bit|32bit/i.test(p)) {
                continue;
            }
            seen[p] = true;
            var appLabel = "";
            try {
                appLabel = app.getAppName(p) || "";
            } catch (e) {}
            if (appLabel) {
                prof.displayName = appLabel + " (" + prof.name + ")";
            } else {
                prof.displayName = prof.name + " (" + p + ")";
            }
            found.push(prof);
        }
    }
    return found;
}

function findInstalledTikTok() {
    var installed = getInstalledPackagesSafe();
    var map = {};
    var i, pkg;
    for (i = 0; i < installed.length; i++) {
        map[installed[i]] = true;
    }
    for (i = 0; i < TIKTOK_PACKAGES.length; i++) {
        pkg = TIKTOK_PACKAGES[i];
        if (map[pkg]) {
            var label = "TikTok";
            try {
                label = app.getAppName(pkg) || "TikTok";
            } catch (e) {}
            return { pkg: pkg, label: label };
        }
    }
    return null;
}

function collectVisibleTexts() {
    var parts = [];
    try {
        var nodes = textMatches(/.+/).find();
        var i, t;
        for (i = 0; i < nodes.size() && i < 80; i++) {
            t = String(nodes.get(i).text() || "").trim();
            if (t) {
                parts.push(t);
            }
        }
    } catch (e) {}
    return parts.join(" | ");
}

function guardNoCaptcha() {
    var blob = collectVisibleTexts();
    if (hasCaptchaText(blob)) {
        try {
            device.vibrate(800);
        } catch (e) {}
        logMsg("PHAT HIEN CAPTCHA! Dung tu dong ngay lap tuc — hay vuot CAPTCHA bang tay.");
        dialogs.alert("Phat hien CAPTCHA", "Script da dung ngay de ban xu ly CAPTCHA bang tay tren man hinh.");
        exit();
    }
}

function clickNode(node) {
    if (!node) {
        return false;
    }
    guardNoCaptcha();
    try {
        if (node.clickable() && node.click()) {
            return true;
        }
    } catch (e) {}
    var p = node;
    var depth = 0;
    while (p && depth < 5) {
        try {
            if (p.clickable() && p.click()) {
                return true;
            }
            p = p.parent();
        } catch (e) {
            break;
        }
        depth++;
    }
    try {
        var b = node.bounds();
        if (b && b.width() > 0 && b.height() > 0) {
            click(b.centerX(), b.centerY());
            return true;
        }
    } catch (e) {}
    return false;
}

function longClickNode(node) {
    if (!node) {
        return false;
    }
    guardNoCaptcha();
    try {
        if (node.longClickable() && node.longClick()) {
            return true;
        }
    } catch (e) {}
    try {
        var b = node.bounds();
        if (b && b.width() > 0 && b.height() > 0) {
            press(b.centerX(), b.centerY(), 950);
            return true;
        }
    } catch (e) {}
    return false;
}

function handlePopupsAndAds(allowShortcutAdd) {
    guardNoCaptcha();
    var handled = false;
    try {
        var btns = clickable(true).find();
        var i, n, lbl, act;
        for (i = 0; i < btns.size() && i < 50; i++) {
            n = btns.get(i);
            lbl = String(n.text() || n.desc() || "").trim();
            if (!lbl) {
                continue;
            }
            act = matchPopupAction(lbl);
            if (!act) {
                continue;
            }
            if (act === "shortcut_add" && !allowShortcutAdd) {
                continue;
            }
            if (clickNode(n)) {
                logMsg("Tu bam [" + act + "]: " + lbl);
                sleep(900);
                handled = true;
                break;
            }
        }
    } catch (e) {}

    // Thu dong nut X quang cao cua app clone mien phi (chi khi khong phai man hinh TikTok)
    if (!handled) {
        try {
            var curPkg = String(currentPackage() || "");
            if (curPkg && curPkg.indexOf("musically") === -1 && curPkg.indexOf("trill") === -1) {
                var closeAd = idMatches(/.*(ad_close|interstitial_close|close_btn|iv_close|btn_close|tt_video_ad_close).*/i).findOne(300);
                if (closeAd && clickNode(closeAd)) {
                    logMsg("Dong quang cao xen ke cua app clone.");
                    sleep(1000);
                    handled = true;
                }
            }
        } catch (e) {}
    }
    return handled;
}

function ensureClonerForeground(clonerPkg) {
    var cur = String(currentPackage() || "");
    if (cur !== clonerPkg) {
        app.launchPackage(clonerPkg);
        sleep(2500);
    }
    var k;
    for (k = 0; k < 4; k++) {
        if (!handlePopupsAndAds(false)) {
            break;
        }
    }
}

function findTargetAppInList(appName, maxScrolls) {
    var reName = new RegExp("^" + appName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$", "i");
    var tries = maxScrolls || 7;
    var s, found;
    for (s = 0; s < tries; s++) {
        handlePopupsAndAds(false);
        found = textMatches(reName).findOne(1200);
        if (found) {
            return found;
        }
        // Thu go o tim kiem neu co
        if (s === 0) {
            var searchBox = className("android.widget.EditText").findOne(500);
            if (searchBox) {
                try {
                    searchBox.setText(appName);
                    sleep(1200);
                    found = textMatches(reName).findOne(1500);
                    if (found) {
                        return found;
                    }
                } catch (e) {}
            }
        }
        var sc = scrollable(true).findOne(500);
        if (sc) {
            sc.scrollForward();
        } else {
            swipe(device.width / 2, Math.floor(device.height * 0.78), device.width / 2, Math.floor(device.height * 0.28), 450);
        }
        sleep(900);
    }
    return null;
}

function uncheckPreselectedExcept(keepName) {
    var keepLow = String(keepName || "TikTok").toLowerCase();
    try {
        var boxes = className("android.widget.CheckBox").checked(true).find();
        var i, cb, parentText;
        for (i = 0; i < boxes.size(); i++) {
            cb = boxes.get(i);
            parentText = "";
            try {
                if (cb.parent()) {
                    var txts = cb.parent().find(textMatches(/.+/));
                    if (txts && txts.size() > 0) {
                        parentText = String(txts.get(0).text() || "").toLowerCase();
                    }
                }
            } catch (e) {}
            if (parentText.indexOf(keepLow) === -1) {
                clickNode(cb);
                sleep(250);
            }
        }
    } catch (e) {}
}

function createShortcutForNode(node) {
    if (!longClickNode(node)) {
        return false;
    }
    sleep(1100);
    var scBtn = textMatches(/(create\s+shortcut|desktop\s+shortcut|t[aạ]o\s+l[oố]i\s+t[aắ]t|add\s+to\s+home)/i).findOne(2200);
    if (!scBtn) {
        back();
        sleep(500);
        return false;
    }
    clickNode(scBtn);
    sleep(1400);
    handlePopupsAndAds(true);
    return true;
}

function renameCloneNode(node, newLabel) {
    if (!longClickNode(node)) {
        return false;
    }
    sleep(1100);
    var rnBtn = textMatches(/(rename|[dđ][oổ]i\s+t[eê]n|edit\s+name|label)/i).findOne(2000);
    if (!rnBtn) {
        back();
        sleep(500);
        return false;
    }
    clickNode(rnBtn);
    sleep(900);
    var inp = className("android.widget.EditText").findOne(2000);
    if (!inp) {
        back();
        return false;
    }
    inp.setText(newLabel);
    sleep(400);
    var saveBtn = textMatches(/^(ok|save|l[uư]u|confirm|x[aá]c\s+nh[aậ]n|done|xong)$/i).findOne(2000);
    if (saveBtn) {
        clickNode(saveBtn);
        sleep(900);
        return true;
    }
    return false;
}

function runLbeParallelSpace(profile, targetApp, opts) {
    ensureClonerForeground(profile.pkg);
    var reTarget = new RegExp("^" + targetApp.label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$", "i");

    // Kiem tra xem da co TikTok tren man hinh chinh cua Parallel Space chua
    var addBtn = textMatches(/(add\s+app|th[eê]m\s+[uứ]ng\s+d[uụ]ng)/i).findOne(2000);
    var existingTikTok = textMatches(reTarget).findOne(1200);

    // Neu dang o man hinh chon app lan dau (co nut Add to Parallel Space)
    var initAdd = textMatches(/(add\s+to\s+parallel|th[eê]m\s+v[aà]o\s+parallel)/i).findOne(1200);
    if (initAdd) {
        logMsg("Dang o man hinh chon app lan dau — bo tich app khac va chon " + targetApp.label);
        uncheckPreselectedExcept(targetApp.label);
        var tk0 = findTargetAppInList(targetApp.label, 6);
        if (tk0) {
            clickNode(tk0);
            sleep(600);
        }
        var btnConfirm0 = textMatches(/(add\s+to\s+parallel|th[eê]m\s+v[aà]o\s+parallel)/i).findOne(2000);
        if (btnConfirm0) {
            clickNode(btnConfirm0);
            sleep(3000);
            handlePopupsAndAds(false);
        }
    } else if (!existingTikTok) {
        if (!addBtn) {
            addBtn = idMatches(/.*(add|fab|btn_add).*/i).findOne(2000);
        }
        if (addBtn) {
            logMsg("Bam [Add app] trong Parallel Space...");
            clickNode(addBtn);
            sleep(2000);
            uncheckPreselectedExcept(targetApp.label);
            var tkItem = findTargetAppInList(targetApp.label, 8);
            if (!tkItem) {
                logMsg("Khong tim thay " + targetApp.label + " trong danh sach them app (co the da duoc clone san).");
            } else {
                clickNode(tkItem);
                sleep(700);
                var btnConfirm = textMatches(/(add\s+to\s+parallel|th[eê]m\s+v[aà]o\s+parallel|add|th[eê]m)/i).findOne(2500);
                if (btnConfirm) {
                    clickNode(btnConfirm);
                    sleep(3000);
                    handlePopupsAndAds(false);
                }
            }
        }
    } else {
        logMsg(targetApp.label + " da co san trong Parallel Space.");
    }

    ensureClonerForeground(profile.pkg);
    var finalNode = textMatches(reTarget).findOne(3000);
    if (finalNode && opts.createShortcut) {
        logMsg("Tao loi tat " + targetApp.label + " ra man hinh chinh...");
        createShortcutForNode(finalNode);
    }
    if (finalNode && opts.warmLaunch) {
        logMsg("Mo khoi tao ban clone " + targetApp.label + "...");
        clickNode(finalNode);
        sleep(3000);
        var need64 = textMatches(/(64bit|64-bit|support)/i).findOne(1500);
        if (need64) {
            logMsg("Parallel Space yeu cau cai goi Parallel Space 64Bit Support tren CH Play.");
            return 1;
        }
        var w;
        for (w = 0; w < 4; w++) {
            guardNoCaptcha();
            handlePopupsAndAds(false);
            sleep(2000);
        }
    }
    return finalNode ? 1 : 0;
}

function runMultiCloneLoop(profile, targetApp, opts) {
    var created = 0;
    var i;
    for (i = 1; i <= opts.count; i++) {
        ensureClonerForeground(profile.pkg);
        var label = buildCloneLabel(opts.prefix, i);
        logMsg("Dang tao ban clone " + i + "/" + opts.count + " (" + label + ")...");

        var addBtn = textMatches(/^(add\s+clone|th[eê]m\s+b[aả]n\s+sao|add\s+app|th[eê]m\s+[uứ]ng\s+d[uụ]ng|clone|\+)$/i).findOne(2000);
        if (!addBtn) {
            addBtn = idMatches(/.*(fab|add_clone|btn_add|iv_add|action_add|add_btn).*/i).findOne(2000);
        }
        if (!addBtn) {
            addBtn = descMatches(/(add\s+clone|add\s+app|th[eê]m|clone)/i).findOne(1500);
        }
        if (!addBtn) {
            logMsg("Khong tim thay nut (+) Them ban sao o luot " + i + " — dung vong lap.");
            break;
        }
        clickNode(addBtn);
        sleep(2000);

        var tkItem = findTargetAppInList(targetApp.label, 8);
        if (!tkItem) {
            logMsg("Khong tim thay " + targetApp.label + " trong danh sach app.");
            back();
            sleep(1000);
            break;
        }
        clickNode(tkItem);
        sleep(1200);

        // Neu Clone App hien o dat ten truoc khi nhan ban
        var nameInp = className("android.widget.EditText").findOne(900);
        if (nameInp && profile.kind === "clone_app") {
            try {
                nameInp.setText(label);
                sleep(400);
            } catch (e) {}
        }

        // Bam nut xac nhan Clone / Add Clone / Nhan ban neu co
        var confirmClone = textMatches(/(clone\s+with|clone\s+tiktok|add\s+clone|nh[aâ]n\s+b[aả]n|t[aạ]o\s+b[aả]n\s+sao|^clone$|^start$)/i).findOne(2500);
        if (confirmClone) {
            clickNode(confirmClone);
            sleep(3000);
        }

        // Neu Clone App o che do cai dat APK doc lap -> tu bam Install / Cai dat -> Done / Xong
        var instBtn = textMatches(/^(install|c[aà]i\s+[dđ][aặ]t)$/i).findOne(2000);
        if (instBtn) {
            logMsg("Dang xac nhan cai dat ban clone APK " + label + "...");
            clickNode(instBtn);
            sleep(6000);
            var doneBtn = textMatches(/^(done|xong)$/i).findOne(12000);
            if (doneBtn) {
                clickNode(doneBtn);
                sleep(1000);
            }
        }

        handlePopupsAndAds(false);
        ensureClonerForeground(profile.pkg);
        created++;

        // Doi ten & tao shortcut cho ban clone moi nhat (Multi Parallel / Super Clone)
        if (profile.supportsRename || opts.createShortcut) {
            var reMatch = new RegExp("^" + targetApp.label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(\\s*\\(?\\d+\\)?)?$", "i");
            var clones = textMatches(reMatch).find();
            if (clones && clones.size() > 0) {
                var newest = clones.get(clones.size() - 1);
                if (profile.supportsRename && profile.kind === "multi_parallel") {
                    renameCloneNode(newest, label);
                    sleep(700);
                    newest = text(label).findOne(1500) || newest;
                }
                if (opts.createShortcut) {
                    createShortcutForNode(newest);
                    sleep(700);
                }
                if (opts.warmLaunch) {
                    logMsg("Mo khoi tao " + label + " (8s)...");
                    clickNode(newest);
                    var w;
                    for (w = 0; w < 4; w++) {
                        guardNoCaptcha();
                        handlePopupsAndAds(false);
                        sleep(2000);
                    }
                    ensureClonerForeground(profile.pkg);
                }
            }
        }
        sleep(1200);
    }
    return created;
}

function main() {
    auto.waitFor();
    console.show();
    logMsg("Bat dau kiem tra app TikTok va app Clone tren may...");

    var targetApp = findInstalledTikTok();
    if (!targetApp) {
        var customTarget = dialogs.rawInput("Khong thay TikTok", "Nhap ten app ban muon clone:", "TikTok");
        if (!customTarget) {
            exit();
        }
        targetApp = { pkg: "", label: String(customTarget).trim() };
    }
    logMsg("App muc tieu: " + targetApp.label + (targetApp.pkg ? " (" + targetApp.pkg + ")" : ""));

    var cloners = findInstalledCloners();
    if (cloners.length === 0) {
        dialogs.alert(
            "Chua cai App Clone",
            "Khong tim thay Parallel Space, Multi Parallel hay Clone App tren may.\nHay cai app clone tu CH Play roi chay lai script."
        );
        exit();
    }

    var selectedProfile = cloners[0];
    if (cloners.length > 1) {
        var names = [];
        var idx;
        for (idx = 0; idx < cloners.length; idx++) {
            names.push(cloners[idx].displayName);
        }
        var pick = dialogs.singleChoice("Chon App Clone de chay tu dong", names, 0);
        if (pick < 0) {
            exit();
        }
        selectedProfile = cloners[pick];
    }

    var defaultCount = selectedProfile.maxPerApp === 1 ? "1" : "5";
    var rawCount = dialogs.rawInput(
        "So luong ban clone (" + selectedProfile.name + ")",
        "Nhap so ban " + targetApp.label + " muon tao:",
        defaultCount
    );
    if (rawCount === null) {
        exit();
    }
    var plan = planCloneCount(selectedProfile, rawCount);
    if (plan.warning) {
        var okContinue = dialogs.confirm("Luu y gioi han Parallel Space", plan.warning + "\n\nVan tao 1 ban ngay bay gio?");
        if (!okContinue) {
            exit();
        }
    }

    var prefix = "TikTok #";
    if (selectedProfile.supportsRename) {
        var rawPrefix = dialogs.rawInput("Dat ten ban clone", "Tien to ten (VD: TikTok # -> TikTok #1, #2...):", "TikTok #");
        if (rawPrefix !== null && String(rawPrefix).trim()) {
            prefix = String(rawPrefix).trim();
        }
    }
    var createShortcut = dialogs.confirm("Tao icon ngoai man hinh chinh?", "Tu dong tao loi tat (Shortcut) ra man hinh chinh cho tung ban clone?");
    var warmLaunch = dialogs.confirm("Mo khoi tao sau khi clone?", "Mo thu tung ban clone ~8 giay sau khi tao xong? (Tu dung ngay neu gap CAPTCHA)");

    var opts = {
        count: plan.effective,
        prefix: prefix,
        createShortcut: !!createShortcut,
        warmLaunch: !!warmLaunch
    };

    logMsg("Chay voi " + selectedProfile.name + " (" + selectedProfile.pkg + "), so ban=" + opts.count);
    var doneCount = 0;
    if (selectedProfile.kind === "lbe_parallel") {
        doneCount = runLbeParallelSpace(selectedProfile, targetApp, opts);
    } else {
        doneCount = runMultiCloneLoop(selectedProfile, targetApp, opts);
    }

    try {
        device.vibrate(300);
    } catch (e) {}
    logMsg("HOAN TAT! Da xu ly " + doneCount + "/" + opts.count + " ban clone " + targetApp.label + ".");
    dialogs.alert("Hoan tat", "Da xu ly xong " + doneCount + "/" + opts.count + " ban clone " + targetApp.label + " bang " + selectedProfile.name + ".");
}

if (typeof module !== "undefined" && module.exports) {
    module.exports = {
        CLONER_PROFILES: CLONER_PROFILES,
        TIKTOK_PACKAGES: TIKTOK_PACKAGES,
        detectClonerProfile: detectClonerProfile,
        planCloneCount: planCloneCount,
        buildCloneLabel: buildCloneLabel,
        hasCaptchaText: hasCaptchaText,
        matchPopupAction: matchPopupAction
    };
} else if (typeof auto !== "undefined") {
    main();
}
