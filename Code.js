var BACKEND_URL = "https://your-backend.onrender.com"; // เปลี่ยนเป็น URL Backend สาธารณะของคุณ
var LINE_TOKEN = "XER+5XJufI5m/CDASrKhhpvKTwQM1CruKiajI06FGU0bSWRwTAr6m4uUTU5Z+5hqlmWESQ/saV36DtwQeM+xgHYXhe4c0WyTTL0//zQ84s86G4dalnmfK+qRTwYH3uHJKp/WwM90pM7kj3QaiksNogdB04t89/1O/w1cDnyilFU=";

/**
 * 1. ฟังก์ชันส่ง Callback อัตโนมัติเมื่อผู้ใช้ส่ง Google Form (ผูกกับ Form Submit Trigger)
 */
function onFormSubmit(e) {
  if (!e || !e.response) return;
  var data = { user_id: "", full_name: "ผู้ใช้งานปุยใจ", faculty: "ทั่วไป", role: "นักศึกษา" };
  
  e.response.getItemResponses().forEach(function(r) {
    var title = r.getItem().getTitle();
    var val = r.getResponse();
    if (/user_id/i.test(title)) data.user_id = val;
    else if (/ชื่อ/i.test(title)) data.full_name = val;
    else if (/คณะ/i.test(title)) data.faculty = val;
    else if (/สถานะ|บทบาท/i.test(title)) data.role = val;
  });

  if (data.user_id) {
    UrlFetchApp.fetch(BACKEND_URL + "/api/register_callback", {
      method: "post",
      contentType: "application/json",
      payload: JSON.stringify(data),
      muteHttpExceptions: true
    });
  }
}

/**
 * 2. ฟังก์ชันส่งข้อความ Push Message เข้า LINE OA โดยตรง
 */
function sendLineMessage(userId, message) {
  if (!userId || !message) return;
  UrlFetchApp.fetch("https://api.line.me/v2/bot/message/push", {
    method: "post",
    contentType: "application/json",
    headers: { Authorization: "Bearer " + (PropertiesService.getScriptProperties().getProperty("LINE_CHANNEL_ACCESS_TOKEN") || LINE_TOKEN) },
    payload: JSON.stringify({ to: userId, messages: [{ type: "text", text: message }] }),
    muteHttpExceptions: true
  });
}
