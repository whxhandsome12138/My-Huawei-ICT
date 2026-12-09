new Promise(function (done) {
  var code = document.getElementById("code");
  if (!code) { done("no-login-form"); return; }
  code.value = "LYF-YCKT-WYKK";
  document.getElementById("login").click();
  setTimeout(function () {
    document.getElementById("query").value = "侧弯这个动作，每次练几组、每侧几次比较合适？";
    document.getElementById("send").click();
    var t0 = Date.now();
    var iv = setInterval(function () {
      var h = (document.getElementById("chat-hint").textContent || "");
      if (h.indexOf("完成") === 0 || h.indexOf("出错") >= 0 || Date.now() - t0 > 240000) {
        clearInterval(iv);
        setTimeout(function () { done(h); }, 1500);
      }
    }, 1000);
  }, 2500);
})