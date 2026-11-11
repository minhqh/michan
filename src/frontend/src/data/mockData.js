// Mock data for the initial UI prototype. Replace with API data during integration.

export const envHistory = [
  { time: "00:00", temp: 29, hum: 70, light: 320 },
  { time: "03:00", temp: 27, hum: 72, light: 5 },
  { time: "06:00", temp: 28, hum: 74, light: 80 },
  { time: "09:00", temp: 31, hum: 76, light: 650 },
  { time: "12:00", temp: 34, hum: 68, light: 980 },
  { time: "15:00", temp: 33, hum: 70, light: 850 },
  { time: "18:00", temp: 32, hum: 73, light: 420 },
  { time: "21:00", temp: 30, hum: 75, light: 60 },
  { time: "23:59", temp: 29, hum: 76, light: 10 },
];

export const sensorHistory = [
  { ts: "2026-09-24 06:10", temp: 28, hum: 74, light: 80, status: "Online" },
  { ts: "2026-09-24 09:00", temp: 31, hum: 76, light: 650, status: "Online" },
  { ts: "2026-09-24 11:30", temp: 33, hum: 69, light: 900, status: "Online" },
  { ts: "2026-09-24 14:00", temp: 34, hum: 68, light: 980, status: "Online" },
  { ts: "2026-09-24 16:00", temp: 33, hum: 70, light: 750, status: "Online" },
  { ts: "2026-09-24 18:30", temp: 32, hum: 72, light: 420, status: "Online" },
  { ts: "2026-09-24 20:00", temp: 30, hum: 74, light: 60, status: "Online" },
  { ts: "2026-09-24 22:00", temp: 29, hum: 75, light: 15, status: "Online" },
];

export const cmdHistory = [
  // {
  //   ts: "2026-09-24 18:45",
  //   voice: "Mi-chan ơi, bật quạt lên",
  //   intent: "TURN_ON_FAN",
  //   conf: 92,
  //   device: "Fan",
  //   source: "Voice",
  //   status: "Success",
  // },
  // {
  //   ts: "2026-09-24 17:30",
  //   voice: "Đóng cửa lại đi Mi-chan",
  //   intent: "CLOSE_DOOR",
  //   conf: 88,
  //   device: "Door",
  //   source: "Voice",
  //   status: "Success",
  // },
  // {
  //   ts: "2026-09-24 15:00",
  //   voice: "Tắt đèn cảnh báo",
  //   intent: "TURN_OFF_LED",
  //   conf: 95,
  //   device: "LED",
  //   source: "Voice",
  //   status: "Success",
  // },
  // {
  //   ts: "2026-09-24 14:20",
  //   voice: "Mi-chan mở cửa ra",
  //   intent: "OPEN_DOOR",
  //   conf: 79,
  //   device: "Door",
  //   source: "Voice",
  //   status: "Failed",
  // },
  // {
  //   ts: "2026-09-24 12:10",
  //   voice: "—",
  //   intent: "TURN_ON_FAN",
  //   conf: 100,
  //   device: "Fan",
  //   source: "Manual",
  //   status: "Success",
  // },
  // {
  //   ts: "2026-09-24 09:05",
  //   voice: "Mi-chan phòng nóng quá",
  //   intent: "TURN_ON_FAN",
  //   conf: 84,
  //   device: "Fan",
  //   source: "Voice",
  //   status: "Success",
  // },
];

export const systemNodes = [
  { label: "Micro:bit", status: "online", latency: "—" },
  { label: "IoT Gateway", status: "online", latency: "12ms" },
  { label: "MQTT / Cloud", status: "online", latency: "45ms" },
  { label: "Backend Server", status: "online", latency: "28ms" },
  { label: "Database", status: "warning", latency: "120ms" },
  { label: "Web Application", status: "online", latency: "8ms" },
];
