var admin = require("firebase-admin");
var fs = require("fs");
var path = require("path");

var serviceAccountPath = path.join(__dirname, "serviceAccountKey.json");
if (!fs.existsSync(serviceAccountPath)) {
  throw new Error("serviceAccountKey.json ไม่พบในโฟลเดอร์ backend กรุณาวางไฟล์ไว้ที่ backend/serviceAccountKey.json");
}

var serviceAccount = require(serviceAccountPath);

admin.initializeApp({
  credential: admin.credential.cert(serviceAccount)
});