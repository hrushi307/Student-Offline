/**
 * server-fallback.ts
 * Pure Node.js (v22 node:sqlite + Express) fallback backend for Cloud Run
 * environments where python3 is unavailable in the production Node container.
 * Uses strictly erasable TypeScript syntax so `node server.ts` executes directly.
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {fileURLToPath} from 'node:url';
import express, {type NextFunction, type Request, type Response, type Router} from 'express';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const GATEWAY_LABEL = 'SIMULATED SMS GATEWAY';
const MAX_SMS_LENGTH = 160;
const SESSION_COOKIE_NAME = 'graminsms_session';
const RUNTIME_SECRET = crypto.randomBytes(32).toString('hex');
const REVOKED_JTIS = new Set<string>();

type AnyRow = Record<string, any>;

function getSecretKey(): string {
  return process.env.SECRET_KEY || RUNTIME_SECRET;
}

function utcNowIso(offsetSeconds = 0): string {
  return new Date(Date.now() + offsetSeconds * 1000).toISOString().replace(/\.\d{3}Z$/, '+00:00');
}

function resolveWritableDbPath(): string {
  if (process.env.DATABASE_PATH) {
    return process.env.DATABASE_PATH;
  }
  const preferred = path.join(__dirname, 'feature-phone-quiz', 'instance', 'quiz.db');
  const preferredDir = path.dirname(preferred);
  try {
    fs.mkdirSync(preferredDir, {recursive: true});
    fs.accessSync(preferredDir, fs.constants.W_OK);
    if (!fs.existsSync(preferred)) {
      return preferred;
    }
    fs.accessSync(preferred, fs.constants.W_OK);
    return preferred;
  } catch {
    return path.join(os.tmpdir(), 'graminsms_quiz.db');
  }
}

function hashPassword(password: string, salt?: string): string {
  const s = salt || crypto.randomBytes(16).toString('hex');
  const dk = crypto.pbkdf2Sync(password, s, 100000, 32, 'sha256').toString('hex');
  return `${s}$${dk}`;
}

function verifyPassword(password: string, storedHash: string): boolean {
  if (!password || !storedHash || !storedHash.includes('$')) return false;
  const [salt, expectedHex] = storedHash.split('$', 2);
  const actualHex = crypto.pbkdf2Sync(password, salt, 100000, 32, 'sha256').toString('hex');
  const a = Buffer.from(actualHex, 'utf8');
  const b = Buffer.from(expectedHex, 'utf8');
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

function createSessionToken(user: AnyRow, expiresIn = 86400): string {
  const role = String(user.role || 'teacher');
  const payload: AnyRow = {
    user_id: user.id,
    role,
    email: user.email || '',
    name: user.name || '',
    jti: crypto.randomBytes(12).toString('hex'),
    exp: Math.floor(Date.now() / 1000) + expiresIn,
  };
  if (role === 'teacher') payload.teacher_id = user.id;
  else payload.student_id = user.id;

  const encoded = Buffer.from(JSON.stringify(payload), 'utf8').toString('base64url');
  const sig = crypto.createHmac('sha256', getSecretKey()).update(encoded).digest('hex');
  return `${encoded}.${sig}`;
}

function verifySessionToken(token: string, requiredRole?: string): AnyRow | null {
  if (!token || !token.includes('.')) return null;
  try {
    const [encoded, sig] = token.split('.', 2);
    const expected = crypto.createHmac('sha256', getSecretKey()).update(encoded).digest('hex');
    const a = Buffer.from(sig, 'utf8');
    const b = Buffer.from(expected, 'utf8');
    if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return null;
    const payload = JSON.parse(Buffer.from(encoded, 'base64url').toString('utf8'));
    if ((payload.exp || 0) < Math.floor(Date.now() / 1000)) return null;
    if (REVOKED_JTIS.has(String(payload.jti || ''))) return null;
    if (payload.role !== 'teacher' && payload.role !== 'student') return null;
    if (requiredRole && payload.role !== requiredRole) return null;
    return payload;
  } catch {
    return null;
  }
}

function enforceSmsLimit(message: string): string {
  const cleaned = String(message || '').replace(/\s+/g, ' ').trim();
  if (cleaned.length <= MAX_SMS_LENGTH) return cleaned;
  return `${cleaned.slice(0, MAX_SMS_LENGTH - 3).trimEnd()}...`;
}

function validateSmsMessage(message: string): [boolean, string] {
  const cleaned = String(message || '').replace(/\s+/g, ' ').trim();
  if (!cleaned) return [false, 'SMS message cannot be empty.'];
  if (cleaned.length > MAX_SMS_LENGTH) {
    return [false, `Message is ${cleaned.length} characters (maximum allowed is ${MAX_SMS_LENGTH}).`];
  }
  return [true, ''];
}

function formatQuestionSms(qOrder: number, totalQ: number, q: AnyRow): string {
  const qType = String(q.question_type || 'MCQ').toUpperCase();
  if (qType === 'TF') {
    const full = `Q${qOrder}/${totalQ}: ${q.question_text} A)True B)False`;
    if (full.length <= MAX_SMS_LENGTH) return full;
    const prefix = `Q${qOrder}/${totalQ}: `;
    const opts = ' A)True B)False';
    const maxLen = Math.max(12, MAX_SMS_LENGTH - prefix.length - opts.length);
    let qt = String(q.question_text || '').trim();
    if (qt.length > maxLen) qt = `${qt.slice(0, maxLen - 2).trimEnd()}..`;
    return `${prefix}${qt}${opts}`.slice(0, MAX_SMS_LENGTH);
  }
  const full = `Q${qOrder}/${totalQ}: ${q.question_text} A)${q.option_a} B)${q.option_b} C)${q.option_c} D)${q.option_d}`;
  if (full.length <= MAX_SMS_LENGTH) return full;
  const compactOpts = ` A)${String(q.option_a || '').slice(0, 14)} B)${String(q.option_b || '').slice(0, 14)} C)${String(q.option_c || '').slice(0, 14)} D)${String(q.option_d || '').slice(0, 14)}`;
  const prefix = `Q${qOrder}/${totalQ}: `;
  const maxQ = Math.max(16, MAX_SMS_LENGTH - prefix.length - compactOpts.length);
  let qt = String(q.question_text || '').trim();
  if (qt.length > maxQ) qt = `${qt.slice(0, maxQ - 2).trimEnd()}..`;
  return enforceSmsLimit(`${prefix}${qt}${compactOpts}`);
}

function buildSchemaAndSeed(db: DatabaseSync): void {
  db.exec(`
    PRAGMA foreign_keys = ON;
    CREATE TABLE IF NOT EXISTS teachers (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL,
      school_name TEXT DEFAULT 'Gramin Vidyalaya',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS students (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      phone_number TEXT NOT NULL UNIQUE,
      grade TEXT DEFAULT 'Grade 8',
      village TEXT DEFAULT 'Rampur',
      email TEXT DEFAULT '',
      username TEXT DEFAULT '',
      password_hash TEXT DEFAULT '',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS quizzes (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      teacher_id INTEGER NOT NULL,
      title TEXT NOT NULL,
      subject TEXT NOT NULL,
      topic TEXT DEFAULT '',
      difficulty TEXT DEFAULT 'Medium',
      duration_minutes INTEGER DEFAULT 15,
      description TEXT DEFAULT '',
      deadline TEXT NOT NULL,
      total_marks INTEGER DEFAULT 0,
      status TEXT DEFAULT 'Active',
      generation_source TEXT DEFAULT 'manual',
      source_filename TEXT DEFAULT '',
      share_token TEXT DEFAULT '',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS questions (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      quiz_id INTEGER NOT NULL,
      question_order INTEGER NOT NULL,
      question_text TEXT NOT NULL,
      option_a TEXT NOT NULL,
      option_b TEXT NOT NULL,
      option_c TEXT NOT NULL,
      option_d TEXT NOT NULL,
      correct_option TEXT NOT NULL,
      question_type TEXT DEFAULT 'MCQ',
      explanation TEXT DEFAULT '',
      marks INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS quiz_assignments (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      quiz_id INTEGER NOT NULL,
      student_id INTEGER NOT NULL,
      status TEXT NOT NULL DEFAULT 'Assigned',
      current_question_order INTEGER NOT NULL DEFAULT 0,
      started_at TEXT,
      completed_at TEXT,
      assigned_at TEXT NOT NULL,
      UNIQUE(quiz_id, student_id)
    );
    CREATE TABLE IF NOT EXISTS student_answers (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      assignment_id INTEGER NOT NULL,
      quiz_id INTEGER NOT NULL,
      student_id INTEGER NOT NULL,
      question_id INTEGER NOT NULL,
      selected_option TEXT NOT NULL,
      is_correct INTEGER NOT NULL,
      marks_awarded INTEGER NOT NULL DEFAULT 0,
      is_late INTEGER NOT NULL DEFAULT 0,
      answered_at TEXT NOT NULL,
      UNIQUE(assignment_id, question_id)
    );
    CREATE TABLE IF NOT EXISTS results (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      assignment_id INTEGER NOT NULL UNIQUE,
      quiz_id INTEGER NOT NULL,
      student_id INTEGER NOT NULL,
      total_questions INTEGER NOT NULL DEFAULT 0,
      correct_answers INTEGER NOT NULL DEFAULT 0,
      incorrect_answers INTEGER NOT NULL DEFAULT 0,
      total_score INTEGER NOT NULL DEFAULT 0,
      max_score INTEGER NOT NULL DEFAULT 0,
      percentage REAL NOT NULL DEFAULT 0.0,
      response_status TEXT NOT NULL DEFAULT 'Assigned',
      updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sms_logs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      quiz_id INTEGER,
      student_id INTEGER,
      student_name TEXT DEFAULT '',
      phone_number TEXT NOT NULL,
      direction TEXT NOT NULL,
      message_text TEXT NOT NULL,
      char_count INTEGER NOT NULL,
      delivery_status TEXT NOT NULL,
      delay_ms INTEGER NOT NULL DEFAULT 0,
      retry_count INTEGER NOT NULL DEFAULT 0,
      attempt_number INTEGER NOT NULL DEFAULT 1,
      gateway_label TEXT NOT NULL DEFAULT 'SIMULATED SMS GATEWAY',
      error_type TEXT DEFAULT '',
      error_reason TEXT DEFAULT '',
      is_test_log INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS uploaded_materials (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      teacher_id INTEGER NOT NULL,
      quiz_id INTEGER,
      original_filename TEXT NOT NULL,
      saved_filename TEXT NOT NULL,
      file_type TEXT NOT NULL,
      file_size_bytes INTEGER NOT NULL DEFAULT 0,
      extracted_char_count INTEGER NOT NULL DEFAULT 0,
      extraction_method TEXT NOT NULL,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS email_logs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      quiz_id INTEGER,
      student_id INTEGER,
      recipient_email TEXT NOT NULL,
      subject TEXT NOT NULL,
      body_preview TEXT NOT NULL,
      delivery_status TEXT NOT NULL,
      share_link TEXT DEFAULT '',
      error_reason TEXT DEFAULT '',
      created_at TEXT NOT NULL
    );
  `);

  const stuCols = (db.prepare('PRAGMA table_info(students)').all() as AnyRow[]).map((c) => c.name);
  if (!stuCols.includes('username')) db.exec("ALTER TABLE students ADD COLUMN username TEXT DEFAULT ''");
  if (!stuCols.includes('password_hash')) db.exec("ALTER TABLE students ADD COLUMN password_hash TEXT DEFAULT ''");
  if (!stuCols.includes('email')) db.exec("ALTER TABLE students ADD COLUMN email TEXT DEFAULT ''");

  const smsCols = (db.prepare('PRAGMA table_info(sms_logs)').all() as AnyRow[]).map((c) => c.name);
  if (!smsCols.includes('student_name')) db.exec("ALTER TABLE sms_logs ADD COLUMN student_name TEXT DEFAULT ''");
  if (!smsCols.includes('attempt_number')) db.exec('ALTER TABLE sms_logs ADD COLUMN attempt_number INTEGER NOT NULL DEFAULT 1');
  if (!smsCols.includes('error_type')) db.exec("ALTER TABLE sms_logs ADD COLUMN error_type TEXT DEFAULT ''");
  if (!smsCols.includes('is_test_log')) db.exec('ALTER TABLE sms_logs ADD COLUMN is_test_log INTEGER NOT NULL DEFAULT 0');

  seedDemoData(db);
}

function seedDemoData(db: DatabaseSync): void {
  const existing = db.prepare('SELECT COUNT(*) AS cnt FROM teachers').get() as AnyRow;
  if (existing && Number(existing.cnt) > 0) return;

  const now = utcNowIso();
  const deadline = utcNowIso(7 * 24 * 3600);
  const demoPass = hashPassword('demo1234');

  const tRes = db
    .prepare('INSERT INTO teachers (name, email, password_hash, school_name, created_at) VALUES (?, ?, ?, ?, ?)')
    .run('Prof. Ananya Sharma', 'teacher@graminsms.edu', demoPass, 'Rampur Public High School', now);
  const teacherId = Number(tRes.lastInsertRowid);

  const studentsSeed = [
    ['Asha Devi', '+919876500001', 'Grade 8', 'Rampur', 'asha.devi@demo.graminsms.edu', 'asha.devi'],
    ['Ravi Kumar', '+919876500002', 'Grade 8', 'Sundarpur', 'ravi.kumar@demo.graminsms.edu', 'ravi.kumar'],
    ['Meena Kumari', '+919876500003', 'Grade 8', 'Kisanpur', 'meena.kumari@demo.graminsms.edu', 'meena.kumari'],
    ['Suresh Patel', '+919876500004', 'Grade 8', 'Devgarh', 'suresh.patel@demo.graminsms.edu', 'suresh.patel'],
    ['Kavita Verma', '+919876500005', 'Grade 8', 'Anandpur', 'kavita.verma@demo.graminsms.edu', 'kavita.verma'],
  ];

  const studentIds: number[] = [];
  const insStu = db.prepare(
    'INSERT INTO students (name, phone_number, grade, village, email, username, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
  );
  for (const s of studentsSeed) {
    const r = insStu.run(s[0], s[1], s[2], s[3], s[4], s[5], hashPassword('demo1234'), now);
    studentIds.push(Number(r.lastInsertRowid));
  }

  const qRes = db
    .prepare(
      `INSERT INTO quizzes (
        teacher_id, title, subject, topic, difficulty, duration_minutes,
        description, deadline, total_marks, status, generation_source, share_token, created_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    )
    .run(
      teacherId,
      'Rural Science & Digital Basics',
      'Science & General Knowledge',
      'Environmental Science',
      'Easy',
      15,
      '5-question revision quiz designed for 160-character SMS delivery on basic keypad phones.',
      deadline,
      5,
      'Active',
      'manual',
      crypto.randomBytes(12).toString('base64url'),
      now,
    );
  const quizId = Number(qRes.lastInsertRowid);

  const questionsSeed: Array<[number, string, string, string, string, string, string, number]> = [
    [1, 'Which gas do plants absorb during photosynthesis?', 'Oxygen', 'Carbon Dioxide', 'Nitrogen', 'Hydrogen', 'B', 1],
    [2, 'Which device works without mobile internet for SMS quizzes?', 'Smartwatch', 'Feature Phone', 'Tablet', 'VR Headset', 'B', 1],
    [3, 'What is the boiling point of pure water at sea level?', '50 C', '80 C', '100 C', '120 C', 'C', 1],
    [4, 'Which renewable energy source uses sunlight panels?', 'Coal', 'Solar', 'Diesel', 'Kerosene', 'B', 1],
    [5, 'What is the maximum length of one standard SMS message?', '80 chars', '120 chars', '160 chars', '500 chars', 'C', 1],
  ];

  const qIds: number[] = [];
  const insQ = db.prepare(
    'INSERT INTO questions (quiz_id, question_order, question_text, option_a, option_b, option_c, option_d, correct_option, marks) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
  );
  for (const q of questionsSeed) {
    const r = insQ.run(quizId, q[0], q[1], q[2], q[3], q[4], q[5], q[6], q[7]);
    qIds.push(Number(r.lastInsertRowid));
  }

  const assignConfigs: Array<[number, string, number, string | null, string | null]> = [
    [studentIds[0], 'Completed', 5, utcNowIso(-3600), utcNowIso(-3200)],
    [studentIds[1], 'Completed', 5, utcNowIso(-3400), utcNowIso(-2900)],
    [studentIds[2], 'Completed', 5, utcNowIso(-3000), utcNowIso(-2400)],
    [studentIds[3], 'No Response', 0, null, null],
    [studentIds[4], 'Assigned', 0, null, null],
  ];

  const aIds: number[] = [];
  const insAssign = db.prepare(
    'INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, started_at, completed_at, assigned_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
  );
  for (const cfg of assignConfigs) {
    const r = insAssign.run(quizId, cfg[0], cfg[1], cfg[2], cfg[3], cfg[4], utcNowIso(-3800));
    aIds.push(Number(r.lastInsertRowid));
  }

  const insSms = db.prepare(
    `INSERT INTO sms_logs (
      quiz_id, student_id, student_name, phone_number, direction, message_text, char_count,
      delivery_status, delay_ms, retry_count, attempt_number, gateway_label, error_type, error_reason, is_test_log, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SIMULATED SMS GATEWAY', '', ?, 0, ?)`,
  );
  const addSms = (
    stuId: number,
    stuName: string,
    phone: string,
    dir: string,
    msg: string,
    status: string,
    delayMs = 0,
    retryCount = 0,
    err = '',
    offset = -3700,
  ) => {
    const trimmed = msg.slice(0, 160);
    insSms.run(quizId, stuId, stuName, phone, dir, trimmed, trimmed.length, status, delayMs, retryCount, retryCount + 1, err, utcNowIso(offset));
  };

  const insAns = db.prepare(
    'INSERT INTO student_answers (assignment_id, quiz_id, student_id, question_id, selected_option, is_correct, marks_awarded, is_late, answered_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)',
  );

  // Asha (4/5)
  const ashaAns = ['B', 'B', 'C', 'B', 'A'];
  addSms(studentIds[0], studentsSeed[0][0], studentsSeed[0][1], 'OUTBOUND', 'You have received a new quiz. Reply START to begin.', 'Delivered', 45, 0, '', -3750);
  addSms(studentIds[0], studentsSeed[0][0], studentsSeed[0][1], 'INBOUND', 'START', 'Received', 0, 0, '', -3600);
  ashaAns.forEach((ans, idx) => {
    const ok = ans === questionsSeed[idx][6] ? 1 : 0;
    insAns.run(aIds[0], quizId, studentIds[0], qIds[idx], ans, ok, ok, utcNowIso(-3550 + idx * 60));
    const q = questionsSeed[idx];
    addSms(studentIds[0], studentsSeed[0][0], studentsSeed[0][1], 'OUTBOUND', `Q${idx + 1}/5: ${q[1]} A)${q[2]} B)${q[3]} C)${q[4]} D)${q[5]}`, 'Delivered', 60, 0, '', -3580 + idx * 60);
    addSms(studentIds[0], studentsSeed[0][0], studentsSeed[0][1], 'INBOUND', ans, 'Received', 0, 0, '', -3550 + idx * 60);
  });
  addSms(studentIds[0], studentsSeed[0][0], studentsSeed[0][1], 'OUTBOUND', 'Quiz completed. Your score is available. Score: 4/5 (80%)', 'Delivered', 50, 0, '', -3200);

  // Ravi (5/5, delayed)
  const raviAns = ['B', 'B', 'C', 'B', 'C'];
  addSms(studentIds[1], studentsSeed[1][0], studentsSeed[1][1], 'OUTBOUND', 'You have received a new quiz. Reply START to begin.', 'Delivered', 1420, 0, 'Simulated rural tower congestion delay', -3740);
  addSms(studentIds[1], studentsSeed[1][0], studentsSeed[1][1], 'INBOUND', 'START', 'Received', 0, 0, '', -3400);
  raviAns.forEach((ans, idx) => {
    insAns.run(aIds[1], quizId, studentIds[1], qIds[idx], ans, 1, 1, utcNowIso(-3350 + idx * 70));
    const q = questionsSeed[idx];
    addSms(studentIds[1], studentsSeed[1][0], studentsSeed[1][1], 'OUTBOUND', `Q${idx + 1}/5: ${q[1]} A)${q[2]} B)${q[3]} C)${q[4]} D)${q[5]}`, 'Delivered', idx % 2 === 0 ? 890 : 110, 0, '', -3380 + idx * 70);
    addSms(studentIds[1], studentsSeed[1][0], studentsSeed[1][1], 'INBOUND', ans, 'Received', 0, 0, '', -3350 + idx * 70);
  });
  addSms(studentIds[1], studentsSeed[1][0], studentsSeed[1][1], 'OUTBOUND', 'Quiz completed. Your score is available. Score: 5/5 (100%)', 'Delivered', 120, 0, '', -2900);

  // Meena (3/5, retried)
  const meenaAns = ['B', 'A', 'C', 'A', 'C'];
  addSms(studentIds[2], studentsSeed[2][0], studentsSeed[2][1], 'OUTBOUND', 'You have received a new quiz. Reply START to begin.', 'Retried', 1650, 1, 'Initial timeout; delivered on 1 retry', -3730);
  addSms(studentIds[2], studentsSeed[2][0], studentsSeed[2][1], 'INBOUND', 'START', 'Received', 0, 0, '', -3000);
  meenaAns.forEach((ans, idx) => {
    const ok = ans === questionsSeed[idx][6] ? 1 : 0;
    insAns.run(aIds[2], quizId, studentIds[2], qIds[idx], ans, ok, ok, utcNowIso(-2950 + idx * 80));
    const q = questionsSeed[idx];
    addSms(studentIds[2], studentsSeed[2][0], studentsSeed[2][1], 'OUTBOUND', `Q${idx + 1}/5: ${q[1]} A)${q[2]} B)${q[3]} C)${q[4]} D)${q[5]}`, idx === 2 ? 'Retried' : 'Delivered', idx === 2 ? 980 : 95, idx === 2 ? 1 : 0, idx === 2 ? 'Weak signal burst; recovered on 1 retry' : '', -2980 + idx * 80);
    addSms(studentIds[2], studentsSeed[2][0], studentsSeed[2][1], 'INBOUND', ans, 'Received', 0, 0, '', -2950 + idx * 80);
  });
  addSms(studentIds[2], studentsSeed[2][0], studentsSeed[2][1], 'OUTBOUND', 'Quiz completed. Your score is available. Score: 3/5 (60%)', 'Delivered', 140, 0, '', -2400);

  // Suresh (Retry Failed)
  addSms(studentIds[3], studentsSeed[3][0], studentsSeed[3][1], 'OUTBOUND', 'You have received a new quiz. Reply START to begin.', 'Retry Failed', 2150, 1, 'Simulated rural tower offline; failed after 1 retry', -3720);

  // Kavita (Assigned)
  addSms(studentIds[4], studentsSeed[4][0], studentsSeed[4][1], 'OUTBOUND', 'You have received a new quiz. Reply START to begin.', 'Delivered', 75, 0, '', -3710);

  const insResult = db.prepare(
    'INSERT INTO results (assignment_id, quiz_id, student_id, total_questions, correct_answers, incorrect_answers, total_score, max_score, percentage, response_status, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
  );
  const resultsSeed: Array<[number, number, number, number, number, number, number, number, number, string]> = [
    [aIds[0], quizId, studentIds[0], 5, 4, 1, 4, 5, 80.0, 'Completed'],
    [aIds[1], quizId, studentIds[1], 5, 5, 0, 5, 5, 100.0, 'Completed'],
    [aIds[2], quizId, studentIds[2], 5, 3, 2, 3, 5, 60.0, 'Completed'],
    [aIds[3], quizId, studentIds[3], 5, 0, 0, 0, 5, 0.0, 'No Response'],
    [aIds[4], quizId, studentIds[4], 5, 0, 0, 0, 5, 0.0, 'Assigned'],
  ];
  for (const r of resultsSeed) {
    insResult.run(...r, now);
  }
}

function generateLocalTopicQuestions(topic: string, numQuestions: number, difficulty: string, questionType: string): AnyRow[] {
  const cleanTopic = topic.trim() || 'General Science';
  const templates = [
    {
      q: `In ${cleanTopic}, which core principle helps ensure reliable real-world operation?`,
      opts: ['Systematic verification and testing', 'Ignoring all constraints', 'Skipping inputs entirely', 'Random guesswork'],
      ans: 'A',
      exp: `Reliable ${cleanTopic} practice depends on systematic verification.`,
    },
    {
      q: `Why is ${cleanTopic} taught in school and community revision modules?`,
      opts: ['It removes all logic', 'It builds foundational problem-solving skills', 'It prevents measurement', 'It works only without data'],
      ans: 'B',
      exp: `${cleanTopic} strengthens practical problem-solving.`,
    },
    {
      q: `Which approach best improves accuracy when applying ${cleanTopic}?`,
      opts: ['Guessing rapidly', 'Skipping definitions', 'Step-by-step validation of inputs', 'Removing all checks'],
      ans: 'C',
      exp: `Step-by-step validation prevents errors in ${cleanTopic}.`,
    },
    {
      q: `What is the key benefit of structured revision in ${cleanTopic} (${difficulty} level)?`,
      opts: ['Confusion', 'Faster concept retention', 'Zero feedback', 'Higher error rates'],
      ans: 'B',
      exp: `Structured revision reinforces long-term retention in ${cleanTopic}.`,
    },
    {
      q: `When solving a ${cleanTopic} problem, what should be checked first?`,
      opts: ['Irrelevant rumors', 'Unrelated decoration', 'Given inputs and boundary conditions', 'Random numbers'],
      ans: 'C',
      exp: `Checking inputs and boundaries is essential in ${cleanTopic}.`,
    },
  ];
  const count = Math.max(1, Math.min(20, Number(numQuestions) || 5));
  const out: AnyRow[] = [];
  for (let i = 0; i < count; i++) {
    const t = templates[i % templates.length];
    if (String(questionType).toUpperCase() === 'TF') {
      out.push({
        question_text: `True or False: Understanding core principles of ${cleanTopic} improves practical problem-solving (#${i + 1}).`,
        option_a: 'True',
        option_b: 'False',
        option_c: '',
        option_d: '',
        correct_option: 'A',
        question_type: 'TF',
        explanation: `Grounded revision concept for ${cleanTopic}.`,
        marks: 1,
      });
    } else {
      out.push({
        question_text: i >= templates.length ? `${t.q} (#${i + 1})` : t.q,
        option_a: t.opts[0],
        option_b: t.opts[1],
        option_c: t.opts[2],
        option_d: t.opts[3],
        correct_option: t.ans,
        question_type: 'MCQ',
        explanation: t.exp,
        marks: 1,
      });
    }
  }
  return out;
}

export function createNodeFallbackRouter(): Router {
  const dbPath = resolveWritableDbPath();
  let db: DatabaseSync;
  try {
    db = new DatabaseSync(dbPath);
  } catch {
    db = new DatabaseSync(':memory:');
  }
  buildSchemaAndSeed(db);

  const router = express.Router();
  router.use(express.json({limit: '6mb'}));

  const sanitizeTeacher = (row: AnyRow): AnyRow => ({
    id: row.id,
    role: 'teacher',
    name: row.name,
    email: row.email,
    username: row.email,
    school_name: row.school_name,
    created_at: row.created_at,
  });

  const sanitizeStudent = (row: AnyRow): AnyRow => ({
    id: row.id,
    role: 'student',
    name: row.name,
    email: row.email || '',
    username: row.username || row.email || row.phone_number,
    phone_number: row.phone_number,
    grade: row.grade,
    village: row.village,
    created_at: row.created_at,
  });

  const parseCookies = (cookieHeader: string): Record<string, string> => {
    const out: Record<string, string> = {};
    for (const part of (cookieHeader || '').split(';')) {
      const idx = part.indexOf('=');
      if (idx > 0) {
        out[part.slice(0, idx).trim()] = decodeURIComponent(part.slice(idx + 1).trim());
      }
    }
    return out;
  };

  const extractToken = (req: Request): {token: string; source: 'bearer' | 'cookie' | null} => {
    const auth = req.headers.authorization || '';
    if (auth.startsWith('Bearer ')) {
      const tok = auth.slice(7).trim();
      if (tok) return {token: tok, source: 'bearer'};
    }
    const cookies = parseCookies(req.headers.cookie || '');
    if (cookies[SESSION_COOKIE_NAME]) {
      return {token: cookies[SESSION_COOKIE_NAME], source: 'cookie'};
    }
    return {token: '', source: null};
  };

  const passesCsrf = (req: Request): boolean => {
    if (['GET', 'HEAD', 'OPTIONS'].includes(req.method)) return true;
    if (req.headers['x-requested-with'] === 'XMLHttpRequest') return true;
    const origin = String(req.headers.origin || '');
    if (origin) {
      try {
        const originHost = new URL(origin).host.toLowerCase();
        const reqHost = String(req.headers['x-forwarded-host'] || req.headers.host || '').toLowerCase();
        if (originHost && reqHost && originHost === reqHost) return true;
      } catch {
        // ignore invalid origin
      }
    }
    return false;
  };

  const setSessionCookie = (req: Request, res: Response, token: string) => {
    const isHttps = req.secure || req.headers['x-forwarded-proto'] === 'https';
    if (isHttps) {
      res.setHeader(
        'Set-Cookie',
        `${SESSION_COOKIE_NAME}=${token}; Path=/; Max-Age=86400; HttpOnly; SameSite=None; Secure; Partitioned`,
      );
    } else {
      res.setHeader('Set-Cookie', `${SESSION_COOKIE_NAME}=${token}; Path=/; Max-Age=86400; HttpOnly; SameSite=Lax`);
    }
  };

  const clearSessionCookie = (req: Request, res: Response) => {
    const isHttps = req.secure || req.headers['x-forwarded-proto'] === 'https';
    if (isHttps) {
      res.setHeader(
        'Set-Cookie',
        `${SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; HttpOnly; SameSite=None; Secure; Partitioned`,
      );
    } else {
      res.setHeader(
        'Set-Cookie',
        `${SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; HttpOnly; SameSite=Lax`,
      );
    }
  };

  const requireRole = (roles: string[]) => (req: Request, res: Response, next: NextFunction) => {
    const {token, source} = extractToken(req);
    if (!token) {
      return res.status(401).json({error: 'Authentication required. Please sign in first.'});
    }
    if (source === 'cookie' && !passesCsrf(req)) {
      return res.status(403).json({error: 'Cross-site request blocked.'});
    }
    const payload = verifySessionToken(token);
    if (!payload) {
      return res.status(401).json({error: 'Invalid or expired session. Please sign in again.'});
    }
    if (!roles.includes(payload.role)) {
      return res.status(403).json({error: 'Unauthorized: you do not have permission for this dashboard.'});
    }
    const uid = payload.user_id || payload.teacher_id || payload.student_id;
    let user: AnyRow | null = null;
    if (payload.role === 'teacher') {
      const row = db.prepare('SELECT id, name, email, school_name, created_at FROM teachers WHERE id = ?').get(uid) as AnyRow | undefined;
      if (row) user = sanitizeTeacher(row);
    } else {
      const row = db
        .prepare('SELECT id, name, phone_number, grade, village, email, username, created_at FROM students WHERE id = ?')
        .get(uid) as AnyRow | undefined;
      if (row) user = sanitizeStudent(row);
    }
    if (!user) return res.status(401).json({error: 'User account not found.'});
    (req as AnyRow).authUser = user;
    next();
  };

  const requireTeacher = requireRole(['teacher']);
  const requireStudent = requireRole(['student']);
  const requireAny = requireRole(['teacher', 'student']);

  const recalculateResult = (assignmentId: number): AnyRow | null => {
    const assign = db.prepare('SELECT id, quiz_id, student_id, status FROM quiz_assignments WHERE id = ?').get(assignmentId) as AnyRow | undefined;
    if (!assign) return null;
    const totals = db
      .prepare('SELECT COUNT(*) AS total_questions, COALESCE(SUM(marks), 0) AS max_score FROM questions WHERE quiz_id = ?')
      .get(assign.quiz_id) as AnyRow;
    const ans = db
      .prepare(
        `SELECT COALESCE(SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END), 0) AS correct_count,
                COALESCE(SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END), 0) AS incorrect_count,
                COALESCE(SUM(marks_awarded), 0) AS total_score
         FROM student_answers WHERE assignment_id = ?`,
      )
      .get(assignmentId) as AnyRow;
    const maxScore = Number(totals.max_score || 0);
    const totalScore = Number(ans.total_score || 0);
    const pct = maxScore > 0 ? Math.round((totalScore / maxScore) * 10000) / 100 : 0;
    const now = utcNowIso();
    const ex = db.prepare('SELECT id FROM results WHERE assignment_id = ?').get(assignmentId) as AnyRow | undefined;
    if (ex) {
      db.prepare(
        'UPDATE results SET total_questions=?, correct_answers=?, incorrect_answers=?, total_score=?, max_score=?, percentage=?, response_status=?, updated_at=? WHERE assignment_id=?',
      ).run(totals.total_questions, ans.correct_count, ans.incorrect_count, totalScore, maxScore, pct, assign.status, now, assignmentId);
    } else {
      db.prepare(
        'INSERT INTO results (assignment_id, quiz_id, student_id, total_questions, correct_answers, incorrect_answers, total_score, max_score, percentage, response_status, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
      ).run(assignmentId, assign.quiz_id, assign.student_id, totals.total_questions, ans.correct_count, ans.incorrect_count, totalScore, maxScore, pct, assign.status, now);
    }
    return {
      assignment_id: assignmentId,
      quiz_id: assign.quiz_id,
      student_id: assign.student_id,
      total_questions: Number(totals.total_questions),
      correct_answers: Number(ans.correct_count),
      incorrect_answers: Number(ans.incorrect_count),
      total_score: totalScore,
      max_score: maxScore,
      percentage: pct,
      response_status: assign.status,
    };
  };

  const logOutboundSms = (
    phone: string,
    msg: string,
    opts: {quizId?: number | null; studentId?: number | null; studentName?: string; status?: string; delayMs?: number; retryCount?: number; attempt?: number; errType?: string; errReason?: string; isTest?: number} = {},
  ): AnyRow => {
    const trimmed = enforceSmsLimit(msg);
    const created = utcNowIso();
    const r = db
      .prepare(
        `INSERT INTO sms_logs (
          quiz_id, student_id, student_name, phone_number, direction, message_text,
          char_count, delivery_status, delay_ms, retry_count, attempt_number,
          gateway_label, error_type, error_reason, is_test_log, created_at
        ) VALUES (?, ?, ?, ?, 'OUTBOUND', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        opts.quizId ?? null,
        opts.studentId ?? null,
        opts.studentName || '',
        phone,
        trimmed,
        trimmed.length,
        opts.status || 'Delivered',
        opts.delayMs ?? 55,
        opts.retryCount ?? 0,
        opts.attempt ?? 1,
        GATEWAY_LABEL,
        opts.errType || '',
        opts.errReason || '',
        opts.isTest ?? 0,
        created,
      );
    return db.prepare('SELECT * FROM sms_logs WHERE id = ?').get(Number(r.lastInsertRowid)) as AnyRow;
  };

  const getQuizWithQuestions = (quizId: number): AnyRow | null => {
    const q = db.prepare('SELECT * FROM quizzes WHERE id = ?').get(quizId) as AnyRow | undefined;
    if (!q) return null;
    const qs = db.prepare('SELECT * FROM questions WHERE quiz_id = ? ORDER BY question_order ASC, id ASC').all(quizId) as AnyRow[];
    return {...q, questions: qs};
  };

  const getStudentDashboardData = (studentId: number): AnyRow => {
    const sRow = db
      .prepare('SELECT id, name, phone_number, grade, village, email, username, created_at FROM students WHERE id = ?')
      .get(studentId) as AnyRow | undefined;
    if (!sRow) throw new Error('Student account not found.');
    const student = sanitizeStudent(sRow);
    const quizRows = db.prepare("SELECT * FROM quizzes WHERE status != 'Draft' ORDER BY id DESC").all() as AnyRow[];
    const nowMs = Date.now();
    const quizzes: AnyRow[] = [];

    for (const q of quizRows) {
      const questions = db.prepare('SELECT * FROM questions WHERE quiz_id = ? ORDER BY question_order ASC, id ASC').all(q.id) as AnyRow[];
      if (!questions.length) continue;
      const assign = db.prepare('SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?').get(q.id, studentId) as AnyRow | undefined;
      const ansRows = db.prepare('SELECT * FROM student_answers WHERE quiz_id = ? AND student_id = ?').all(q.id, studentId) as AnyRow[];
      const ansMap = new Map<number, AnyRow>();
      for (const a of ansRows) ansMap.set(Number(a.question_id), a);
      const resRow = assign ? (db.prepare('SELECT * FROM results WHERE assignment_id = ?').get(assign.id) as AnyRow | undefined) : undefined;
      const deadlinePassed = nowMs > new Date(q.deadline).getTime();
      const status = assign ? assign.status : deadlinePassed ? 'Late' : 'Available';
      const isCompleted = status === 'Completed';

      const safeQuestions = questions.map((item) => {
        const a = ansMap.get(Number(item.id));
        const obj: AnyRow = {
          id: item.id,
          question_order: item.question_order,
          question_text: item.question_text,
          option_a: item.option_a,
          option_b: item.option_b,
          option_c: item.option_c,
          option_d: item.option_d,
          question_type: item.question_type || 'MCQ',
          marks: item.marks,
          answered: Boolean(a),
          selected_option: a ? a.selected_option : null,
          is_correct: a ? Boolean(a.is_correct) : null,
        };
        if (a || isCompleted) {
          obj.correct_option = item.correct_option;
          obj.explanation = item.explanation || '';
        }
        return obj;
      });

      const maxScore = safeQuestions.reduce((acc, cur) => acc + Number(cur.marks || 1), 0);
      const correctCount = resRow ? Number(resRow.correct_answers) : ansRows.filter((a) => a.is_correct === 1).length;
      const incorrectCount = resRow ? Number(resRow.incorrect_answers) : ansRows.filter((a) => a.is_correct === 0).length;
      const totalScore = resRow ? Number(resRow.total_score) : ansRows.reduce((acc, a) => acc + Number(a.marks_awarded || 0), 0);
      const pct = resRow ? Number(resRow.percentage) : maxScore > 0 ? Math.round((totalScore / maxScore) * 10000) / 100 : 0;
      const nextUn = safeQuestions.find((sq) => !sq.answered);

      quizzes.push({
        id: q.id,
        title: q.title,
        subject: q.subject,
        topic: q.topic || q.subject,
        difficulty: q.difficulty || 'Medium',
        duration_minutes: q.duration_minutes || 15,
        deadline: q.deadline,
        is_deadline_passed: deadlinePassed,
        total_marks: maxScore,
        total_questions: safeQuestions.length,
        answered_count: ansRows.length,
        submission_status: status,
        current_question_order: nextUn ? nextUn.question_order : safeQuestions.length,
        score_summary: {
          correct_answers: correctCount,
          incorrect_answers: incorrectCount,
          total_score: totalScore,
          max_score: maxScore,
          percentage: pct,
        },
        questions: safeQuestions,
      });
    }
    return {student, quizzes};
  };

  // Health & Auth
  router.get('/health', (_req, res) => {
    res.json({status: 'ok', gateway_label: GATEWAY_LABEL, message: 'GraminSMS Quiz Node runtime is running.'});
  });

  router.post('/auth/login', (req, res) => {
    const identifier = String(req.body?.identifier || req.body?.email || req.body?.username || '').trim();
    const password = String(req.body?.password || '');
    const role = String(req.body?.role || 'teacher').trim().toLowerCase();
    if (role !== 'teacher' && role !== 'student') {
      return res.status(400).json({error: 'Role must be Teacher or Student.'});
    }
    if (!identifier || !password) {
      return res.status(400).json({error: 'Email/Username and password are required.'});
    }
    let user: AnyRow | null = null;
    if (role === 'teacher') {
      const row = db
        .prepare('SELECT id, name, email, password_hash, school_name, created_at FROM teachers WHERE LOWER(email)=LOWER(?) OR LOWER(name)=LOWER(?) LIMIT 1')
        .get(identifier, identifier) as AnyRow | undefined;
      if (row && verifyPassword(password, row.password_hash)) user = sanitizeTeacher(row);
    } else {
      const cleanedPhone = identifier.replace(/[^\d+]/g, '');
      const row = db
        .prepare('SELECT * FROM students WHERE LOWER(email)=LOWER(?) OR LOWER(username)=LOWER(?) OR phone_number=? LIMIT 1')
        .get(identifier, identifier, cleanedPhone || identifier) as AnyRow | undefined;
      if (row && verifyPassword(password, row.password_hash)) user = sanitizeStudent(row);
    }
    if (!user) return res.status(401).json({error: 'Invalid email/username, password, or selected role.'});
    const token = createSessionToken(user);
    setSessionCookie(req, res, token);
    res.json({
      token,
      user,
      role,
      redirect_to: role === 'teacher' ? '/teacher.html' : '/student.html',
      teacher: role === 'teacher' ? user : null,
      student: role === 'student' ? user : null,
    });
  });

  router.post('/auth/demo-login', (req, res) => {
    const role = String(req.body?.role || 'teacher').trim().toLowerCase();
    if (role !== 'teacher' && role !== 'student') return res.status(400).json({error: "Role must be 'teacher' or 'student'."});
    let user: AnyRow;
    if (role === 'teacher') {
      const row = db.prepare('SELECT id, name, email, school_name, created_at FROM teachers ORDER BY id ASC LIMIT 1').get() as AnyRow | undefined;
      if (!row) return res.status(400).json({error: 'No demo teacher found.'});
      user = sanitizeTeacher(row);
    } else {
      let row = db.prepare("SELECT * FROM students WHERE phone_number LIKE '%00005' LIMIT 1").get() as AnyRow | undefined;
      if (!row) row = db.prepare('SELECT * FROM students ORDER BY id ASC LIMIT 1').get() as AnyRow | undefined;
      if (!row) return res.status(400).json({error: 'No demo student found.'});
      user = sanitizeStudent(row);
    }
    const token = createSessionToken(user);
    setSessionCookie(req, res, token);
    res.json({
      token,
      user,
      role,
      redirect_to: role === 'teacher' ? '/teacher.html' : '/student.html',
      teacher: role === 'teacher' ? user : null,
      student: role === 'student' ? user : null,
    });
  });

  router.post('/auth/forgot-password', (req, res) => {
    const identifier = String(req.body?.identifier || req.body?.email || req.body?.username || '').trim();
    const role = String(req.body?.role || 'student').trim().toLowerCase();
    const verifyVal = String(req.body?.verification_value || '').trim();
    const newPass = String(req.body?.new_password || '');
    if (!identifier || !verifyVal || newPass.length < 6) {
      return res.status(400).json({error: 'Provide valid identifier, verification detail, and password (min 6 chars).'});
    }
    if (role === 'teacher') {
      const row = db.prepare('SELECT id, email, school_name FROM teachers WHERE LOWER(email)=LOWER(?)').get(identifier) as AnyRow | undefined;
      if (!row || String(row.school_name).trim().toLowerCase() !== verifyVal.toLowerCase()) {
        return res.status(400).json({error: 'Could not verify teacher email and school name.'});
      }
      db.prepare('UPDATE teachers SET password_hash = ? WHERE id = ?').run(hashPassword(newPass), row.id);
      return res.json({reset: true, role: 'teacher', message: 'Password updated securely. You can now sign in with your new password.'});
    }
    const row = db
      .prepare('SELECT id, name, phone_number FROM students WHERE LOWER(email)=LOWER(?) OR LOWER(username)=LOWER(?) OR phone_number=? LIMIT 1')
      .get(identifier, identifier, identifier) as AnyRow | undefined;
    if (!row) return res.status(400).json({error: 'Student account not found.'});
    const dIn = verifyVal.replace(/\D/g, '');
    const dStored = String(row.phone_number).replace(/\D/g, '');
    if (verifyVal !== row.phone_number && !(dIn.length >= 4 && dStored.endsWith(dIn))) {
      return res.status(400).json({error: 'Phone verification did not match our student record.'});
    }
    db.prepare('UPDATE students SET password_hash = ? WHERE id = ?').run(hashPassword(newPass), row.id);
    res.json({reset: true, role: 'student', message: 'Password updated securely. You can now sign in with your new password.'});
  });

  router.post('/auth/logout', (req, res) => {
    const {token, source} = extractToken(req);
    if (source === 'cookie' && !passesCsrf(req)) return res.status(403).json({error: 'Cross-site request blocked.'});
    const payload = verifySessionToken(token);
    if (payload?.jti) REVOKED_JTIS.add(String(payload.jti));
    clearSessionCookie(req, res);
    res.json({logged_out: true});
  });

  router.get('/auth/me', requireAny, (req, res) => {
    const user = (req as AnyRow).authUser;
    res.json({
      authenticated: true,
      user,
      role: user.role,
      teacher: user.role === 'teacher' ? user : null,
      student: user.role === 'student' ? user : null,
    });
  });

  router.get('/dashboard/overview', (_req, res) => {
    const totalStudents = (db.prepare('SELECT COUNT(*) AS cnt FROM students').get() as AnyRow).cnt;
    const totalQuizzes = (db.prepare('SELECT COUNT(*) AS cnt FROM quizzes').get() as AnyRow).cnt;
    const draftQuizzes = (db.prepare("SELECT COUNT(*) AS cnt FROM quizzes WHERE status = 'Draft'").get() as AnyRow).cnt;
    const totalMessages = (db.prepare("SELECT COUNT(*) AS cnt FROM sms_logs WHERE direction = 'OUTBOUND'").get() as AnyRow).cnt;
    const totalResponses = (db.prepare('SELECT COUNT(*) AS cnt FROM student_answers').get() as AnyRow).cnt;
    const completedAssignments = (db.prepare("SELECT COUNT(*) AS cnt FROM quiz_assignments WHERE status = 'Completed'").get() as AnyRow).cnt;
    const totalEmails = (db.prepare('SELECT COUNT(*) AS cnt FROM email_logs').get() as AnyRow).cnt;
    res.json({
      total_students: Number(totalStudents),
      total_quizzes: Number(totalQuizzes),
      draft_quizzes: Number(draftQuizzes),
      total_messages_sent: Number(totalMessages),
      total_responses_received: Number(totalResponses),
      completed_assignments: Number(completedAssignments),
      total_emails_logged: Number(totalEmails),
      gateway_label: GATEWAY_LABEL,
    });
  });

  // Students CRUD
  router.get('/students', requireTeacher, (_req, res) => {
    const rows = db
      .prepare('SELECT id, name, phone_number, grade, village, email, username, created_at FROM students ORDER BY id ASC')
      .all() as AnyRow[];
    res.json({students: rows.map(sanitizeStudent)});
  });

  router.post('/students', requireTeacher, (req, res) => {
    const name = String(req.body?.name || '').trim();
    const phone = String(req.body?.phone_number || '').trim();
    if (!name || !phone) return res.status(400).json({error: 'Name and phone number are required.'});
    const dup = db.prepare('SELECT id FROM students WHERE phone_number = ?').get(phone);
    if (dup) return res.status(400).json({error: 'A student with this phone number already exists.'});
    const email = String(req.body?.email || '').trim();
    const rawUser = String(req.body?.username || '').trim() || name.toLowerCase().replace(/[^a-z0-9]+/g, '.').replace(/^\.+|\.+$/g, '') || `stu${Date.now()}`;
    const pass = String(req.body?.password || '') || 'demo1234';
    const r = db
      .prepare('INSERT INTO students (name, phone_number, grade, village, email, username, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)')
      .run(name, phone, String(req.body?.grade || 'Grade 8'), String(req.body?.village || 'Rampur'), email, rawUser, hashPassword(pass), utcNowIso());
    const row = db.prepare('SELECT id, name, phone_number, grade, village, email, username, created_at FROM students WHERE id = ?').get(Number(r.lastInsertRowid)) as AnyRow;
    res.status(201).json({student: sanitizeStudent(row)});
  });

  router.delete('/students/:id', requireTeacher, (req, res) => {
    const id = Number(req.params.id);
    const info = db.prepare('DELETE FROM students WHERE id = ?').run(id);
    if (!info.changes) return res.status(404).json({error: 'Student not found.'});
    res.json({deleted: true, student_id: id});
  });

  // Quizzes CRUD & Generation
  router.get('/quizzes', requireTeacher, (_req, res) => {
    const rows = db
      .prepare(
        `SELECT q.*, (SELECT COUNT(*) FROM questions qs WHERE qs.quiz_id = q.id) AS question_count
         FROM quizzes q ORDER BY q.id DESC`,
      )
      .all();
    res.json({quizzes: rows});
  });

  router.get('/materials', requireTeacher, (_req, res) => {
    const rows = db
      .prepare('SELECT m.*, q.title AS quiz_title FROM uploaded_materials m LEFT JOIN quizzes q ON q.id = m.quiz_id ORDER BY m.id DESC')
      .all();
    res.json({materials: rows});
  });

  router.get('/quizzes/:id', requireTeacher, (req, res) => {
    const q = getQuizWithQuestions(Number(req.params.id));
    if (!q) return res.status(404).json({error: 'Quiz not found.'});
    res.json({quiz: q});
  });

  router.post('/quizzes', requireTeacher, (req, res) => {
    const teacher = (req as AnyRow).authUser;
    const title = String(req.body?.title || '').trim();
    const subject = String(req.body?.subject || '').trim() || 'General';
    if (!title) return res.status(400).json({error: 'Quiz title is required.'});
    const deadline = String(req.body?.deadline || '') || utcNowIso(7 * 24 * 3600);
    const r = db
      .prepare(
        `INSERT INTO quizzes (teacher_id, title, subject, topic, difficulty, duration_minutes, description, deadline, total_marks, status, generation_source, share_token, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'manual', ?, ?)`,
      )
      .run(
        teacher.id,
        title,
        subject,
        String(req.body?.topic || subject),
        String(req.body?.difficulty || 'Medium'),
        Number(req.body?.duration_minutes || 15),
        String(req.body?.description || ''),
        deadline,
        String(req.body?.status || 'Active'),
        crypto.randomBytes(12).toString('base64url'),
        utcNowIso(),
      );
    res.status(201).json({quiz: getQuizWithQuestions(Number(r.lastInsertRowid))});
  });

  router.post('/quizzes/generate-topic', requireTeacher, (req, res) => {
    const teacher = (req as AnyRow).authUser;
    const topic = String(req.body?.topic || '').trim();
    if (!topic) return res.status(400).json({error: 'Please enter a topic name.'});
    const numQuestions = Number(req.body?.num_questions || 5);
    const difficulty = String(req.body?.difficulty || 'Medium');
    const questionType = String(req.body?.question_type || 'MCQ');
    const durationMinutes = Number(req.body?.duration_minutes || 15);
    const deadline = String(req.body?.deadline || '') || utcNowIso(7 * 24 * 3600);
    const title = String(req.body?.title || '').trim() || `${topic} (${difficulty} Quiz)`;
    const questions = generateLocalTopicQuestions(topic, numQuestions, difficulty, questionType);
    const totalMarks = questions.reduce((acc, q) => acc + Number(q.marks || 1), 0);

    const qr = db
      .prepare(
        `INSERT INTO quizzes (teacher_id, title, subject, topic, difficulty, duration_minutes, description, deadline, total_marks, status, generation_source, share_token, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Draft', 'local_fallback', ?, ?)`,
      )
      .run(
        teacher.id,
        title,
        topic,
        topic,
        difficulty,
        durationMinutes,
        `Generated ${questions.length} ${questionType} questions for ${topic} (local fallback).`,
        deadline,
        totalMarks,
        crypto.randomBytes(12).toString('base64url'),
        utcNowIso(),
      );
    const quizId = Number(qr.lastInsertRowid);
    const insQ = db.prepare(
      'INSERT INTO questions (quiz_id, question_order, question_text, option_a, option_b, option_c, option_d, correct_option, question_type, explanation, marks) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    );
    questions.forEach((q, i) => {
      insQ.run(quizId, i + 1, q.question_text, q.option_a, q.option_b, q.option_c, q.option_d, q.correct_option, q.question_type, q.explanation, q.marks);
    });
    res.status(201).json({
      quiz: getQuizWithQuestions(quizId),
      generation_source: 'local_fallback',
      generator_note: `Generated ${questions.length} draft questions for "${topic}". Review and approve before publishing.`,
    });
  });

  router.post('/quizzes/generate-material', requireTeacher, express.raw({type: 'multipart/form-data', limit: '6mb'}), (req, res) => {
    const teacher = (req as AnyRow).authUser;
    const rawBuf = Buffer.isBuffer(req.body) ? req.body : Buffer.from('');
    const rawStr = rawBuf.toString('utf8');
    const fnMatch = rawStr.match(/filename="([^"]+)"/);
    const filename = fnMatch ? path.basename(fnMatch[1]) : 'study_notes.txt';
    const ext = path.extname(filename).toLowerCase();
    const allowed = ['.pdf', '.docx', '.pptx', '.txt', '.csv', '.xlsx'];
    if (!allowed.includes(ext)) {
      return res.status(400).json({error: `Unsupported file format '${ext}'. Supported formats: ${allowed.join(', ')}.`});
    }
    const questions = generateLocalTopicQuestions(filename.replace(ext, ''), 5, 'Medium', 'MCQ');
    const qr = db
      .prepare(
        `INSERT INTO quizzes (teacher_id, title, subject, topic, difficulty, duration_minutes, description, deadline, total_marks, status, generation_source, source_filename, share_token, created_at)
         VALUES (?, ?, 'Study Material Quiz', ?, 'Medium', 15, ?, ?, ?, 'Draft', 'material_local', ?, ?, ?)`,
      )
      .run(
        teacher.id,
        `Study Quiz: ${filename}`.slice(0, 120),
        filename,
        `Grounded draft quiz generated from ${filename}.`,
        utcNowIso(7 * 24 * 3600),
        questions.length,
        filename,
        crypto.randomBytes(12).toString('base64url'),
        utcNowIso(),
      );
    const quizId = Number(qr.lastInsertRowid);
    const insQ = db.prepare(
      'INSERT INTO questions (quiz_id, question_order, question_text, option_a, option_b, option_c, option_d, correct_option, question_type, explanation, marks) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    );
    questions.forEach((q, i) => {
      insQ.run(quizId, i + 1, q.question_text, q.option_a, q.option_b, q.option_c, q.option_d, q.correct_option, q.question_type, q.explanation, q.marks);
    });
    const mRes = db
      .prepare(
        'INSERT INTO uploaded_materials (teacher_id, quiz_id, original_filename, saved_filename, file_type, file_size_bytes, extracted_char_count, extraction_method, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
      )
      .run(teacher.id, quizId, filename, filename, ext, rawBuf.length, rawStr.length, 'node_fallback', utcNowIso());

    res.status(201).json({
      quiz: getQuizWithQuestions(quizId),
      material: {
        id: Number(mRes.lastInsertRowid),
        original_filename: filename,
        file_type: ext,
        size_bytes: rawBuf.length,
        extracted_char_count: rawStr.length,
        extraction_method: 'node_fallback',
      },
      generation_source: 'material_local',
      generator_note: `Generated ${questions.length} draft questions from ${filename}.`,
    });
  });

  router.post('/quizzes/:id/publish', requireTeacher, (req, res) => {
    const qid = Number(req.params.id);
    const status = String(req.body?.status || 'Published');
    const q = getQuizWithQuestions(qid);
    if (!q) return res.status(404).json({error: 'Quiz not found.'});
    const token = q.share_token || crypto.randomBytes(12).toString('base64url');
    db.prepare('UPDATE quizzes SET status = ?, share_token = ? WHERE id = ?').run(status, token, qid);
    const updated = getQuizWithQuestions(qid);
    const origin = `${req.headers['x-forwarded-proto'] || req.protocol}://${req.headers['x-forwarded-host'] || req.headers.host || '127.0.0.1:3000'}`;
    res.json({quiz: updated, share_url: `${origin}/quiz-link.html?token=${token}`});
  });

  router.post('/quizzes/:id/questions', requireTeacher, (req, res) => {
    const qid = Number(req.params.id);
    const q = getQuizWithQuestions(qid);
    if (!q) return res.status(404).json({error: 'Quiz not found.'});
    const nextOrder = (q.questions?.length || 0) + 1;
    const marks = Number(req.body?.marks || 1);
    const r = db
      .prepare(
        'INSERT INTO questions (quiz_id, question_order, question_text, option_a, option_b, option_c, option_d, correct_option, question_type, explanation, marks) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
      )
      .run(
        qid,
        nextOrder,
        String(req.body?.question_text || ''),
        String(req.body?.option_a || ''),
        String(req.body?.option_b || ''),
        String(req.body?.option_c || ''),
        String(req.body?.option_d || ''),
        String(req.body?.correct_option || 'A').toUpperCase(),
        String(req.body?.question_type || 'MCQ'),
        String(req.body?.explanation || ''),
        marks,
      );
    db.prepare('UPDATE quizzes SET total_marks = (SELECT COALESCE(SUM(marks),0) FROM questions WHERE quiz_id = ?) WHERE id = ?').run(qid, qid);
    const row = db.prepare('SELECT * FROM questions WHERE id = ?').get(Number(r.lastInsertRowid));
    res.status(201).json({question: row});
  });

  router.put('/quizzes/:id/questions/:qid', requireTeacher, (req, res) => {
    const quizId = Number(req.params.id);
    const questionId = Number(req.params.qid);
    db.prepare(
      'UPDATE questions SET question_text=?, option_a=?, option_b=?, option_c=?, option_d=?, correct_option=?, marks=?, question_type=?, explanation=? WHERE id=? AND quiz_id=?',
    ).run(
      String(req.body?.question_text || ''),
      String(req.body?.option_a || ''),
      String(req.body?.option_b || ''),
      String(req.body?.option_c || ''),
      String(req.body?.option_d || ''),
      String(req.body?.correct_option || 'A').toUpperCase(),
      Number(req.body?.marks || 1),
      String(req.body?.question_type || 'MCQ'),
      String(req.body?.explanation || ''),
      questionId,
      quizId,
    );
    db.prepare('UPDATE quizzes SET total_marks = (SELECT COALESCE(SUM(marks),0) FROM questions WHERE quiz_id = ?) WHERE id = ?').run(quizId, quizId);
    const row = db.prepare('SELECT * FROM questions WHERE id = ?').get(questionId);
    res.json({question: row});
  });

  router.delete('/quizzes/:id/questions/:qid', requireTeacher, (req, res) => {
    const quizId = Number(req.params.id);
    const questionId = Number(req.params.qid);
    db.prepare('DELETE FROM questions WHERE id = ? AND quiz_id = ?').run(questionId, quizId);
    const remaining = db.prepare('SELECT id FROM questions WHERE quiz_id = ? ORDER BY question_order ASC, id ASC').all(quizId) as AnyRow[];
    remaining.forEach((row, idx) => db.prepare('UPDATE questions SET question_order = ? WHERE id = ?').run(idx + 1, row.id));
    db.prepare('UPDATE quizzes SET total_marks = (SELECT COALESCE(SUM(marks),0) FROM questions WHERE quiz_id = ?) WHERE id = ?').run(quizId, quizId);
    res.json({deleted: true, quiz: getQuizWithQuestions(quizId)});
  });

  router.post('/quizzes/:id/questions/:qid/regenerate', requireTeacher, (req, res) => {
    const quizId = Number(req.params.id);
    const questionId = Number(req.params.qid);
    const quiz = getQuizWithQuestions(quizId);
    if (!quiz) return res.status(404).json({error: 'Quiz not found.'});
    const fresh = generateLocalTopicQuestions(quiz.topic || quiz.subject, 1, quiz.difficulty, 'MCQ')[0];
    db.prepare('UPDATE questions SET question_text=?, option_a=?, option_b=?, option_c=?, option_d=?, correct_option=?, explanation=? WHERE id=? AND quiz_id=?').run(
      fresh.question_text,
      fresh.option_a,
      fresh.option_b,
      fresh.option_c,
      fresh.option_d,
      fresh.correct_option,
      fresh.explanation,
      questionId,
      quizId,
    );
    res.json({question: db.prepare('SELECT * FROM questions WHERE id = ?').get(questionId)});
  });

  router.post('/quizzes/:id/send', requireTeacher, (req, res) => {
    const quizId = Number(req.params.id);
    const quiz = getQuizWithQuestions(quizId);
    if (!quiz) return res.status(404).json({error: 'Quiz not found.'});
    if (quiz.status === 'Draft') return res.status(400).json({error: 'Please approve and publish the quiz before sending.'});
    const sids: number[] = Array.isArray(req.body?.student_ids) ? req.body.student_ids.map(Number) : [];
    const dispatches: AnyRow[] = [];
    for (const sid of sids) {
      const stu = db.prepare('SELECT * FROM students WHERE id = ?').get(sid) as AnyRow | undefined;
      if (!stu) continue;
      let assign = db.prepare('SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?').get(quizId, sid) as AnyRow | undefined;
      if (!assign) {
        const ar = db
          .prepare("INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, assigned_at) VALUES (?, ?, 'Assigned', 0, ?)")
          .run(quizId, sid, utcNowIso());
        assign = {id: Number(ar.lastInsertRowid)};
      }
      recalculateResult(Number(assign.id));
      const log = logOutboundSms(stu.phone_number, 'You have received a new quiz. Reply START to begin.', {
        quizId,
        studentId: stu.id,
        studentName: stu.name,
        status: 'Delivered',
        delayMs: 65,
      });
      dispatches.push({student_id: stu.id, student_name: stu.name, assignment_id: assign.id, ...log});
    }
    res.json({quiz_id: quizId, quiz_title: quiz.title, gateway_label: GATEWAY_LABEL, sent_count: dispatches.length, dispatches});
  });

  router.post('/quizzes/:id/distribute-email', requireTeacher, (req, res) => {
    const quizId = Number(req.params.id);
    const quiz = getQuizWithQuestions(quizId);
    if (!quiz) return res.status(404).json({error: 'Quiz not found.'});
    const origin = `${req.headers['x-forwarded-proto'] || req.protocol}://${req.headers['x-forwarded-host'] || req.headers.host || '127.0.0.1:3000'}`;
    const shareUrl = `${origin}/quiz-link.html?token=${quiz.share_token}`;
    const sids: number[] = Array.isArray(req.body?.student_ids) ? req.body.student_ids.map(Number) : [];
    const dispatches: AnyRow[] = [];
    for (const sid of sids) {
      const stu = db.prepare('SELECT * FROM students WHERE id = ?').get(sid) as AnyRow | undefined;
      if (!stu) continue;
      const body = `Hello ${stu.name},\n\nQuiz: ${quiz.title}\nOpen link: ${shareUrl}`;
      const r = db
        .prepare(
          "INSERT INTO email_logs (quiz_id, student_id, recipient_email, subject, body_preview, delivery_status, share_link, error_reason, created_at) VALUES (?, ?, ?, ?, ?, 'Preview Only (SMTP Not Configured)', ?, '', ?)",
        )
        .run(quizId, stu.id, stu.email || 'no-email@demo.local', `Quiz Invitation: ${quiz.title}`, body, shareUrl, utcNowIso());
      dispatches.push(db.prepare('SELECT * FROM email_logs WHERE id = ?').get(Number(r.lastInsertRowid)) as AnyRow);
    }
    res.json({quiz_id: quizId, quiz_title: quiz.title, share_url: shareUrl, smtp_configured: false, dispatches});
  });

  router.post('/quizzes/:id/share-link', requireTeacher, (req, res) => {
    const quizId = Number(req.params.id);
    const quiz = getQuizWithQuestions(quizId);
    if (!quiz) return res.status(404).json({error: 'Quiz not found.'});
    const token = quiz.share_token || crypto.randomBytes(12).toString('base64url');
    db.prepare("UPDATE quizzes SET status = 'Published', share_token = ? WHERE id = ?").run(token, quizId);
    const origin = `${req.headers['x-forwarded-proto'] || req.protocol}://${req.headers['x-forwarded-host'] || req.headers.host || '127.0.0.1:3000'}`;
    res.json({quiz_id: quizId, share_token: token, share_url: `${origin}/quiz-link.html?token=${token}`});
  });

  // Public Web Quiz Link
  router.get('/public/quiz/:token', (req, res) => {
    const q = db.prepare('SELECT * FROM quizzes WHERE share_token = ?').get(req.params.token) as AnyRow | undefined;
    if (!q) return res.status(404).json({error: 'Quiz link is invalid or expired.'});
    if (q.status === 'Draft') return res.status(403).json({error: 'This quiz is still a draft.'});
    const qs = (db.prepare('SELECT * FROM questions WHERE quiz_id = ? ORDER BY question_order ASC, id ASC').all(q.id) as AnyRow[]).map((item) => ({
      id: item.id,
      question_order: item.question_order,
      question_text: item.question_text,
      option_a: item.option_a,
      option_b: item.option_b,
      option_c: item.option_c,
      option_d: item.option_d,
      question_type: item.question_type || 'MCQ',
      marks: item.marks,
    }));
    res.json({quiz: {...q, questions: qs}});
  });

  router.post('/public/quiz/:token/submit', (req, res) => {
    const q = db.prepare('SELECT * FROM quizzes WHERE share_token = ?').get(req.params.token) as AnyRow | undefined;
    if (!q) return res.status(404).json({error: 'Invalid or unknown quiz link.'});
    const stu = req.body?.student_id
      ? (db.prepare('SELECT * FROM students WHERE id = ?').get(Number(req.body.student_id)) as AnyRow | undefined)
      : (db.prepare('SELECT * FROM students WHERE phone_number = ?').get(String(req.body?.phone_number || '').trim()) as AnyRow | undefined);
    if (!stu) return res.status(400).json({error: 'Student not found.'});
    const questions = db.prepare('SELECT * FROM questions WHERE quiz_id = ? ORDER BY question_order ASC, id ASC').all(q.id) as AnyRow[];
    let assign = db.prepare('SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?').get(q.id, stu.id) as AnyRow | undefined;
    if (assign?.status === 'Completed') return res.status(400).json({error: 'Duplicate submission blocked: already completed.'});
    const now = utcNowIso();
    if (!assign) {
      const ar = db
        .prepare("INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, started_at, assigned_at) VALUES (?, ?, 'In Progress', 1, ?, ?)")
        .run(q.id, stu.id, now, now);
      assign = {id: Number(ar.lastInsertRowid)};
    }
    const answers = req.body?.answers || {};
    const feedback: AnyRow[] = [];
    for (const item of questions) {
      const choice = String(answers[String(item.id)] || '').trim().toUpperCase();
      const ok = choice === item.correct_option ? 1 : 0;
      db.prepare(
        'INSERT INTO student_answers (assignment_id, quiz_id, student_id, question_id, selected_option, is_correct, marks_awarded, is_late, answered_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)',
      ).run(assign.id, q.id, stu.id, item.id, choice, ok, ok ? item.marks : 0, now);
      feedback.push({
        question_id: item.id,
        question_order: item.question_order,
        question_text: item.question_text,
        selected_option: choice,
        correct_option: item.correct_option,
        is_correct: Boolean(ok),
        explanation: item.explanation || '',
      });
    }
    db.prepare("UPDATE quiz_assignments SET status = 'Completed', current_question_order = ?, completed_at = ? WHERE id = ?").run(
      questions.length,
      now,
      assign.id,
    );
    const result = recalculateResult(Number(assign.id));
    res.json({quiz_title: q.title, student_name: stu.name, result, feedback});
  });

  // Student Dashboard APIs
  router.get('/student/quizzes', requireStudent, (req, res) => {
    const stu = (req as AnyRow).authUser;
    res.json(getStudentDashboardData(stu.id));
  });

  router.post('/student/quiz/:id/start', requireStudent, (req, res) => {
    const stu = (req as AnyRow).authUser;
    const quizId = Number(req.params.id);
    const quiz = getQuizWithQuestions(quizId);
    if (!quiz || quiz.status === 'Draft') return res.status(400).json({error: 'Quiz not found or not published yet.'});
    let assign = db.prepare('SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?').get(quizId, stu.id) as AnyRow | undefined;
    const now = utcNowIso();
    let shouldLog = false;
    if (!assign) {
      const r = db
        .prepare("INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, started_at, assigned_at) VALUES (?, ?, 'In Progress', 1, ?, ?)")
        .run(quizId, stu.id, now, now);
      assign = {id: Number(r.lastInsertRowid)};
      shouldLog = true;
    } else if (assign.status === 'Assigned' || assign.status === 'No Response') {
      db.prepare("UPDATE quiz_assignments SET status = 'In Progress', current_question_order = 1, started_at = COALESCE(started_at, ?) WHERE id = ?").run(
        now,
        assign.id,
      );
      shouldLog = true;
    }
    recalculateResult(Number(assign.id));
    if (shouldLog && quiz.questions.length > 0) {
      logOutboundSms(stu.phone_number, formatQuestionSms(1, quiz.questions.length, quiz.questions[0]), {
        quizId,
        studentId: stu.id,
        studentName: stu.name,
      });
    }
    const dash = getStudentDashboardData(stu.id);
    res.json({student: dash.student, quiz: dash.quizzes.find((q: AnyRow) => q.id === quizId)});
  });

  router.post('/student/quiz/:id/answer', requireStudent, (req, res) => {
    const stu = (req as AnyRow).authUser;
    const quizId = Number(req.params.id);
    const questionId = Number(req.body?.question_id);
    const choice = String(req.body?.selected_option || '').trim().toUpperCase();
    const quiz = getQuizWithQuestions(quizId);
    if (!quiz) return res.status(400).json({error: 'Quiz not found.'});
    const q = quiz.questions.find((item: AnyRow) => item.id === questionId);
    if (!q) return res.status(400).json({error: 'Question not found.'});
    if (!['A', 'B', 'C', 'D'].includes(choice)) return res.status(400).json({error: 'Please select a valid option.'});
    const now = utcNowIso();
    let assign = db.prepare('SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?').get(quizId, stu.id) as AnyRow | undefined;
    if (!assign) {
      const r = db
        .prepare("INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, started_at, assigned_at) VALUES (?, ?, 'In Progress', ?, ?, ?)")
        .run(quizId, stu.id, q.question_order, now, now);
      assign = {id: Number(r.lastInsertRowid)};
    }
    const dup = db.prepare('SELECT id FROM student_answers WHERE assignment_id = ? AND question_id = ?').get(assign.id, questionId);
    if (dup) return res.status(400).json({error: 'You have already submitted an answer for this question.'});
    const ok = choice === q.correct_option ? 1 : 0;
    db.prepare(
      'INSERT INTO student_answers (assignment_id, quiz_id, student_id, question_id, selected_option, is_correct, marks_awarded, is_late, answered_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)',
    ).run(assign.id, quizId, stu.id, questionId, choice, ok, ok ? q.marks : 0, now);

    const answeredRows = db.prepare('SELECT question_id FROM student_answers WHERE assignment_id = ?').all(assign.id) as AnyRow[];
    const answeredSet = new Set(answeredRows.map((r) => Number(r.question_id)));
    const nextQ = quiz.questions.find((item: AnyRow) => !answeredSet.has(Number(item.id)));
    const completedNow = !nextQ;
    if (nextQ) {
      db.prepare("UPDATE quiz_assignments SET status = 'In Progress', current_question_order = ? WHERE id = ?").run(nextQ.question_order, assign.id);
    } else {
      db.prepare("UPDATE quiz_assignments SET status = 'Completed', current_question_order = ?, completed_at = ? WHERE id = ?").run(
        quiz.questions.length,
        now,
        assign.id,
      );
    }
    const result = recalculateResult(Number(assign.id)) as AnyRow;
    const notes: AnyRow[] = [];
    notes.push(
      logOutboundSms(
        stu.phone_number,
        ok ? 'Correct! Your answer has been recorded successfully.' : `Incorrect. Correct answer: ${q.correct_option}. Your answer has been recorded successfully.`,
        {quizId, studentId: stu.id, studentName: stu.name},
      ),
    );
    if (completedNow) {
      notes.push(
        logOutboundSms(
          stu.phone_number,
          `Quiz completed. Your score is available. Score: ${result.total_score}/${result.max_score} (${Math.round(result.percentage)}%)`,
          {quizId, studentId: stu.id, studentName: stu.name},
        ),
      );
    }
    const dash = getStudentDashboardData(stu.id);
    res.json({
      question_id: questionId,
      selected_option: choice,
      correct_option: q.correct_option,
      is_correct: Boolean(ok),
      explanation: q.explanation || '',
      completed: completedNow,
      result,
      quiz: dash.quizzes.find((item: AnyRow) => item.id === quizId),
      sms_notifications: notes,
    });
  });

  // SMS Error Simulator (Teacher + Student)
  const runSmsSimulation = (caseName: string, targetStudentId?: number) => {
    let stu = targetStudentId
      ? (db.prepare('SELECT * FROM students WHERE id = ?').get(targetStudentId) as AnyRow | undefined)
      : undefined;
    if (!stu) stu = db.prepare("SELECT * FROM students WHERE phone_number LIKE '%00005' LIMIT 1").get() as AnyRow | undefined;
    if (!stu) stu = db.prepare('SELECT * FROM students ORDER BY id ASC LIMIT 1').get() as AnyRow | undefined;
    if (!stu) throw new Error('No student found for SMS testing.');

    const insertTest = (
      phone: string,
      msg: string,
      charCount: number,
      status: string,
      delayMs: number,
      retryCount: number,
      attemptNumber: number,
      errorType: string,
      errorReason: string,
      caseKey: string,
      alertMessage: string,
      statusColor: string,
    ): AnyRow => {
      const r = db
        .prepare(
          `INSERT INTO sms_logs (
            quiz_id, student_id, student_name, phone_number, direction, message_text,
            char_count, delivery_status, delay_ms, retry_count, attempt_number,
            gateway_label, error_type, error_reason, is_test_log, created_at
          ) VALUES (NULL, ?, ?, ?, 'OUTBOUND', ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)`,
        )
        .run(stu!.id, stu!.name, phone, msg, charCount, status, delayMs, retryCount, attemptNumber, GATEWAY_LABEL, errorType, errorReason, utcNowIso());
      const row = db.prepare('SELECT * FROM sms_logs WHERE id = ?').get(Number(r.lastInsertRowid)) as AnyRow;
      return {...row, case_key: caseKey, retried: retryCount > 0, alert_message: alertMessage, status_color: statusColor};
    };

    const runCase = (k: string): AnyRow => {
      if (k === 'invalid_phone') {
        const msg = 'You have received a new quiz. Reply START to begin.';
        return insertTest('99-INVALID-NUM', msg, msg.length, 'Failed', 15, 0, 1, 'Invalid Phone Number', 'Invalid or missing phone number. Action: Ask the teacher to verify the student phone number.', k, 'SMS Failed: Invalid phone number. Please check the student contact details.', 'red');
      }
      if (k === 'network_unavailable') {
        const msg = 'Q1/5: Which gas do plants absorb during photosynthesis? A)Oxygen B)CO2 C)Nitrogen D)Hydrogen';
        return insertTest(stu!.phone_number, msg, msg.length, 'Failed', 1450, 1, 2, 'Network Unavailable', 'SMS gateway could not connect because the network is unavailable. Action: Automatically retry once.', k, 'SMS Failed: Network unavailable. The system is attempting one retry.', 'red');
      }
      if (k === 'delivery_timeout') {
        const msg = 'Q2/5: Which device works without internet for SMS quizzes? A)Watch B)Feature Phone C)Tablet D)VR';
        return insertTest(stu!.phone_number, msg, msg.length, 'Delayed / Failed', 2650, 1, 2, 'Message Delivery Timeout', 'SMS delivery confirmation timed out. Action: Retry once and update delivery status.', k, 'SMS Delayed: Delivery confirmation timed out. Please check the gateway status.', 'yellow');
      }
      const overlong = 'SIMULATED TEST QUIZ QUESTION: Which renewable energy source converts sunlight directly into electricity using photovoltaic silicon panels across rural village microgrids and community schools? Reply A, B, C, or D.';
      const [validLen, valReason] = validateSmsMessage(overlong);
      const preview = `[BLOCKED ${overlong.length}/${MAX_SMS_LENGTH} chars] ${overlong.slice(0, 115)}...`;
      return insertTest(stu!.phone_number, preview, validLen ? preview.length : overlong.length, 'Failed', 0, 0, 1, 'Message Too Long', `SMS exceeds 160-character limit. Action: Shorten message. (${valReason})`, 'message_too_long', 'SMS Failed: Message exceeds 160 characters. Please shorten the message.', 'red');
    };

    const c = caseName.trim().toLowerCase();
    if (c === 'success') {
      const msg = 'You have received a new quiz. Reply START to begin.';
      const rec = insertTest(stu.phone_number, msg, msg.length, 'Delivered', 85, 0, 1, '', 'Simulated test SMS delivered successfully.', 'success', 'SMS Delivered: Test message delivered cleanly within 160 characters.', 'green');
      return {gateway_label: GATEWAY_LABEL, case: 'success', student: sanitizeStudent(stu), alerts: [rec.alert_message], records: [rec]};
    }
    if (c === 'failure') {
      const rec = runCase('network_unavailable');
      return {gateway_label: GATEWAY_LABEL, case: 'failure', student: sanitizeStudent(stu), alerts: [rec.alert_message], records: [rec]};
    }
    if (c === 'delayed') {
      const msg = 'Q1/5: Which renewable energy uses solar panels? A)Coal B)Solar C)Diesel D)Gas Reply A, B, C or D.';
      const rec = insertTest(stu.phone_number, msg, msg.length, 'Delayed', 2150, 1, 2, 'Message Delivery Timeout', 'SMS delivery confirmation was delayed; retried once cleanly.', 'delayed', 'SMS Delayed: Delivery confirmation timed out. Please check the gateway status.', 'yellow');
      return {gateway_label: GATEWAY_LABEL, case: 'delayed', student: sanitizeStudent(stu), alerts: [rec.alert_message], records: [rec]};
    }
    const recs = [runCase('invalid_phone'), runCase('network_unavailable'), runCase('delivery_timeout'), runCase('message_too_long')];
    return {gateway_label: GATEWAY_LABEL, case: 'all_errors', student: sanitizeStudent(stu), alerts: recs.map((r) => r.alert_message), records: recs};
  };

  router.post('/student/simulate-errors', requireStudent, (req, res) => {
    const stu = (req as AnyRow).authUser;
    res.json(runSmsSimulation('all_errors', stu.id));
  });

  router.get('/student/test-logs', requireStudent, (req, res) => {
    const stu = (req as AnyRow).authUser;
    const rows = db.prepare('SELECT * FROM sms_logs WHERE is_test_log = 1 AND student_id = ? ORDER BY id DESC').all(stu.id);
    res.json({logs: rows});
  });

  router.post('/student/test-logs/reset', requireStudent, (req, res) => {
    const stu = (req as AnyRow).authUser;
    const info = db.prepare('DELETE FROM sms_logs WHERE is_test_log = 1 AND student_id = ?').run(stu.id);
    res.json({cleared: Number(info.changes)});
  });

  router.post('/sms-test/simulate', requireTeacher, (req, res) => {
    const c = String(req.body?.case || 'all_errors');
    const sid = req.body?.student_id ? Number(req.body.student_id) : undefined;
    res.json(runSmsSimulation(c, sid));
  });

  router.get('/sms-test/logs', requireTeacher, (_req, res) => {
    const rows = db
      .prepare("SELECT l.*, COALESCE(NULLIF(l.student_name,''), s.name, 'Demo Student') AS student_name FROM sms_logs l LEFT JOIN students s ON s.id = l.student_id WHERE l.is_test_log = 1 ORDER BY l.id DESC")
      .all();
    res.json({logs: rows});
  });

  router.post('/sms-test/reset', requireTeacher, (_req, res) => {
    const info = db.prepare('DELETE FROM sms_logs WHERE is_test_log = 1').run();
    res.json({reset: true, cleared: Number(info.changes), message: 'Simulated SMS test logs cleared.'});
  });

  // Feature-Phone SMS Inbox & Reply
  router.get('/student/inbox', requireAny, (req, res) => {
    const user = (req as AnyRow).authUser;
    const stuId = user.role === 'student' ? user.id : Number(req.query.student_id || 0);
    const stuRow = stuId
      ? (db.prepare('SELECT * FROM students WHERE id = ?').get(stuId) as AnyRow | undefined)
      : (db.prepare('SELECT * FROM students WHERE phone_number = ?').get(String(req.query.phone || '')) as AnyRow | undefined);
    if (!stuRow) return res.status(404).json({error: 'Student not found.'});
    const messages = db.prepare('SELECT * FROM sms_logs WHERE student_id = ? ORDER BY id ASC').all(stuRow.id);
    const assign = db
      .prepare(
        `SELECT qa.*, q.title AS quiz_title, q.subject, q.deadline, q.total_marks,
                (SELECT COUNT(*) FROM questions qs WHERE qs.quiz_id = q.id) AS total_questions
         FROM quiz_assignments qa JOIN quizzes q ON q.id = qa.quiz_id
         WHERE qa.student_id = ? ORDER BY qa.id DESC LIMIT 1`,
      )
      .get(stuRow.id) as AnyRow | undefined;
    let currentQ: AnyRow | null = null;
    let resultRow: AnyRow | null = null;
    if (assign) {
      resultRow = (db.prepare('SELECT * FROM results WHERE assignment_id = ?').get(assign.id) as AnyRow | undefined) || null;
      if (assign.status === 'In Progress' && Number(assign.current_question_order) > 0) {
        currentQ =
          (db
            .prepare('SELECT id, question_order, question_text, option_a, option_b, option_c, option_d, question_type, marks FROM questions WHERE quiz_id = ? AND question_order = ?')
            .get(assign.quiz_id, assign.current_question_order) as AnyRow | undefined) || null;
      }
    }
    res.json({student: sanitizeStudent(stuRow), assignment: assign || null, current_question: currentQ, result: resultRow, messages});
  });

  router.post('/student/reply', requireAny, (req, res) => {
    const user = (req as AnyRow).authUser;
    const stuId = user.role === 'student' ? user.id : Number(req.body?.student_id || 0);
    const stu = stuId ? (db.prepare('SELECT * FROM students WHERE id = ?').get(stuId) as AnyRow | undefined) : undefined;
    if (!stu) return res.status(400).json({error: 'Student not found.'});
    const rawReply = String(req.body?.message || '').trim();
    if (!rawReply) {
      const out = logOutboundSms(stu.phone_number, 'Empty reply. Send START to begin a quiz or reply A, B, C, or D.', {studentId: stu.id, studentName: stu.name});
      return res.json({status: 'empty', outbound_messages: [out]});
    }
    const assign = db
      .prepare('SELECT qa.*, q.title AS quiz_title, q.deadline FROM quiz_assignments qa JOIN quizzes q ON q.id = qa.quiz_id WHERE qa.student_id = ? ORDER BY qa.id DESC LIMIT 1')
      .get(stu.id) as AnyRow | undefined;
    db.prepare(
      "INSERT INTO sms_logs (quiz_id, student_id, student_name, phone_number, direction, message_text, char_count, delivery_status, delay_ms, retry_count, attempt_number, gateway_label, is_test_log, created_at) VALUES (?, ?, ?, ?, 'INBOUND', ?, ?, 'Received', 0, 0, 1, ?, 0, ?)",
    ).run(assign?.quiz_id || null, stu.id, stu.name, stu.phone_number, rawReply, rawReply.length, GATEWAY_LABEL, utcNowIso());

    if (!assign) {
      const out = logOutboundSms(stu.phone_number, 'No quiz is currently assigned to your number.', {studentId: stu.id, studentName: stu.name});
      return res.json({status: 'no_assignment', outbound_messages: [out]});
    }
    const questions = db.prepare('SELECT * FROM questions WHERE quiz_id = ? ORDER BY question_order ASC, id ASC').all(assign.quiz_id) as AnyRow[];
    const norm = rawReply.toUpperCase();
    if (norm === 'START') {
      if (assign.status === 'Completed') {
        const r = recalculateResult(assign.id) as AnyRow;
        const out = logOutboundSms(stu.phone_number, `Quiz completed. Your score is available. Score: ${r.total_score}/${r.max_score} (${Math.round(r.percentage)}%)`, {quizId: assign.quiz_id, studentId: stu.id, studentName: stu.name});
        return res.json({status: 'already_completed', outbound_messages: [out], result: r});
      }
      const nextOrder = Math.max(1, Number(assign.current_question_order || 1));
      db.prepare("UPDATE quiz_assignments SET status = 'In Progress', current_question_order = ?, started_at = COALESCE(started_at, ?) WHERE id = ?").run(nextOrder, utcNowIso(), assign.id);
      recalculateResult(assign.id);
      const q = questions.find((item) => item.question_order === nextOrder) || questions[0];
      const out = logOutboundSms(stu.phone_number, formatQuestionSms(q.question_order, questions.length, q), {quizId: assign.quiz_id, studentId: stu.id, studentName: stu.name});
      return res.json({status: 'started', outbound_messages: [out]});
    }
    if (assign.status === 'Completed') {
      const r = recalculateResult(assign.id) as AnyRow;
      const out = logOutboundSms(stu.phone_number, `Duplicate reply ignored. Quiz completed. Your score is available. Score: ${r.total_score}/${r.max_score}`, {quizId: assign.quiz_id, studentId: stu.id, studentName: stu.name});
      return res.json({status: 'duplicate_ignored', outbound_messages: [out], result: r});
    }
    if (!['A', 'B', 'C', 'D'].includes(norm)) {
      const out = logOutboundSms(stu.phone_number, `Invalid answer '${rawReply.slice(0, 16)}'. Please reply A, B, C, or D.`, {quizId: assign.quiz_id, studentId: stu.id, studentName: stu.name});
      return res.json({status: 'invalid_answer', outbound_messages: [out]});
    }
    const currentQ = questions.find((item) => item.question_order === assign.current_question_order) || questions[0];
    const ok = norm === currentQ.correct_option ? 1 : 0;
    db.prepare(
      'INSERT OR IGNORE INTO student_answers (assignment_id, quiz_id, student_id, question_id, selected_option, is_correct, marks_awarded, is_late, answered_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)',
    ).run(assign.id, assign.quiz_id, stu.id, currentQ.id, norm, ok, ok ? currentQ.marks : 0, utcNowIso());
    const outs: AnyRow[] = [];
    outs.push(
      logOutboundSms(
        stu.phone_number,
        ok ? 'Correct! Your answer has been recorded successfully.' : `Incorrect. Correct answer: ${currentQ.correct_option}. Your answer has been recorded successfully.`,
        {quizId: assign.quiz_id, studentId: stu.id, studentName: stu.name},
      ),
    );
    const nextQ = questions.find((item) => item.question_order > currentQ.question_order);
    if (nextQ) {
      db.prepare("UPDATE quiz_assignments SET current_question_order = ?, status = 'In Progress' WHERE id = ?").run(nextQ.question_order, assign.id);
      const r = recalculateResult(assign.id);
      outs.push(logOutboundSms(stu.phone_number, formatQuestionSms(nextQ.question_order, questions.length, nextQ), {quizId: assign.quiz_id, studentId: stu.id, studentName: stu.name}));
      return res.json({status: 'answered', is_correct: Boolean(ok), outbound_messages: outs, result: r});
    }
    db.prepare("UPDATE quiz_assignments SET status = 'Completed', current_question_order = ?, completed_at = ? WHERE id = ?").run(questions.length, utcNowIso(), assign.id);
    const r = recalculateResult(assign.id) as AnyRow;
    outs.push(logOutboundSms(stu.phone_number, `Quiz completed. Your score is available. Score: ${r.total_score}/${r.max_score} (${Math.round(r.percentage)}%)`, {quizId: assign.quiz_id, studentId: stu.id, studentName: stu.name}));
    res.json({status: 'completed', is_correct: Boolean(ok), outbound_messages: outs, result: r});
  });

  // Reports & Analytics
  const buildResultsData = () => {
    const results = db
      .prepare(
        `SELECT r.*, s.name AS student_name, s.phone_number, s.grade, s.village, q.title AS quiz_title, q.subject, q.deadline,
                (SELECT l.delivery_status FROM sms_logs l WHERE l.student_id = r.student_id AND l.quiz_id = r.quiz_id AND l.direction = 'OUTBOUND' ORDER BY l.id DESC LIMIT 1) AS latest_delivery_status
         FROM results r JOIN students s ON s.id = r.student_id JOIN quizzes q ON q.id = r.quiz_id
         ORDER BY r.percentage DESC, r.total_score DESC, s.name ASC`,
      )
      .all() as AnyRow[];
    const nonResponders = db
      .prepare(
        `SELECT qa.id AS assignment_id, qa.quiz_id, qa.student_id, qa.status, qa.assigned_at, s.name AS student_name, s.phone_number, s.village, q.title AS quiz_title
         FROM quiz_assignments qa JOIN students s ON s.id = qa.student_id JOIN quizzes q ON q.id = qa.quiz_id
         WHERE qa.status IN ('Assigned', 'No Response', 'Late')
           AND NOT EXISTS (SELECT 1 FROM student_answers sa WHERE sa.assignment_id = qa.id)
         ORDER BY qa.assigned_at DESC`,
      )
      .all() as AnyRow[];
    const completed = results.filter((r) => r.response_status === 'Completed').length;
    const inProg = results.filter((r) => r.response_status === 'In Progress').length;
    const activeRows = results.filter((r) => r.response_status === 'Completed' || r.response_status === 'In Progress');
    const avgPct = activeRows.length ? Math.round((activeRows.reduce((a, b) => a + Number(b.percentage || 0), 0) / activeRows.length) * 100) / 100 : 0;
    return {
      results,
      leaderboard: results,
      non_responders: nonResponders,
      summary: {total_assigned: results.length, completed, in_progress: inProg, non_responders: nonResponders.length, average_percentage: avgPct},
    };
  };

  router.get('/results', requireTeacher, (_req, res) => res.json(buildResultsData()));
  router.get('/non-responders', requireTeacher, (_req, res) => res.json({non_responders: buildResultsData().non_responders}));

  router.get('/delivery-reports', requireTeacher, (_req, res) => {
    const logs = db
      .prepare(
        "SELECT l.*, COALESCE(NULLIF(l.student_name,''), s.name, 'Unknown') AS student_name, q.title AS quiz_title FROM sms_logs l LEFT JOIN students s ON s.id = l.student_id LEFT JOIN quizzes q ON q.id = l.quiz_id ORDER BY l.id DESC",
      )
      .all() as AnyRow[];
    const outbound = logs.filter((l) => l.direction === 'OUTBOUND');
    const inbound = logs.filter((l) => l.direction === 'INBOUND');
    res.json({
      gateway_label: GATEWAY_LABEL,
      logs,
      failed_records: outbound.filter((l) => ['Failed', 'Retry Failed', 'Retried', 'Delayed', 'Delayed / Failed'].includes(l.delivery_status)),
      counts: {
        total_outbound: outbound.length,
        total_inbound: inbound.length,
        test_logs_count: outbound.filter((l) => l.is_test_log).length,
        status_breakdown: {
          Delivered: outbound.filter((l) => l.delivery_status === 'Delivered').length,
          Retried: outbound.filter((l) => l.delivery_status === 'Retried').length,
          Delayed: outbound.filter((l) => l.delivery_status === 'Delayed' || l.delivery_status === 'Delayed / Failed').length,
          'Retry Failed': outbound.filter((l) => l.delivery_status === 'Retry Failed').length,
          Failed: outbound.filter((l) => l.delivery_status === 'Failed').length,
          Pending: outbound.filter((l) => l.delivery_status === 'Pending').length,
        },
      },
    });
  });

  router.get('/email-reports', requireTeacher, (_req, res) => {
    const logs = db
      .prepare('SELECT e.*, s.name AS student_name, q.title AS quiz_title FROM email_logs e LEFT JOIN students s ON s.id = e.student_id LEFT JOIN quizzes q ON q.id = e.quiz_id ORDER BY e.id DESC')
      .all();
    res.json({logs});
  });

  router.get('/reports/download', requireTeacher, (req, res) => {
    const fmt = String(req.query.format || 'csv').trim().toLowerCase();
    const data = buildResultsData();
    const lines = ['STUDENT-WISE QUIZ RESULTS', 'Student,Phone,Quiz,Score,Max,Percentage,Status'];
    for (const r of data.results) {
      lines.push(`"${r.student_name}","${r.phone_number}","${r.quiz_title}",${r.total_score},${r.max_score},${r.percentage}%,"${r.response_status}"`);
    }
    const csvText = lines.join('\n');
    if (fmt === 'csv') {
      res.setHeader('Content-Type', 'text/csv; charset=utf-8');
      res.setHeader('Content-Disposition', 'attachment; filename="graminsms_quiz_report.csv"');
      return res.send(csvText);
    }
    res.setHeader('Content-Type', 'text/plain; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="graminsms_quiz_report.${fmt === 'pdf' ? 'txt' : 'csv'}"`);
    return res.send(csvText);
  });

  router.post('/demo/reset', requireTeacher, (_req, res) => {
    for (const tbl of ['email_logs', 'uploaded_materials', 'sms_logs', 'results', 'student_answers', 'quiz_assignments', 'questions', 'quizzes', 'students', 'teachers']) {
      db.exec(`DELETE FROM ${tbl};`);
    }
    seedDemoData(db);
    res.json({reset: true, message: 'Demo scenario restored.'});
  });

  return router;
}
