/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, {useEffect, useMemo, useState} from 'react';
import {
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Eye,
  EyeOff,
  LogOut,
  Smartphone,
  BookOpen,
  Users,
  Send,
  Download,
  RefreshCw,
  Upload,
  ShieldCheck,
} from 'lucide-react';

type Role = 'teacher' | 'student';
type QuestionType = 'MCQ' | 'TF';

interface StudentRecord {
  id: number;
  name: string;
  username: string;
  email: string;
  phone: string;
  grade: string;
  village: string;
  password: string;
}

interface QuestionItem {
  id: number;
  order: number;
  text: string;
  optionA: string;
  optionB: string;
  optionC: string;
  optionD: string;
  correct: string;
  type: QuestionType;
  explanation: string;
  marks: number;
}

interface QuizRecord {
  id: number;
  title: string;
  subject: string;
  difficulty: string;
  durationMinutes: number;
  status: 'Draft' | 'Published';
  questions: QuestionItem[];
}

interface StudentAnswer {
  quizId: number;
  studentId: number;
  questionId: number;
  selected: string;
  isCorrect: boolean;
}

interface SmsLog {
  id: number;
  studentId: number;
  studentName: string;
  phone: string;
  direction: 'OUTBOUND' | 'INBOUND';
  message: string;
  chars: number;
  status: string;
  retryCount: number;
  attempt: number;
  errorType: string;
  reason: string;
  color: 'green' | 'yellow' | 'red';
  isTest: boolean;
  createdAt: string;
}

interface AppState {
  teacherPassword: string;
  students: StudentRecord[];
  quizzes: QuizRecord[];
  assignedQuizIds: Record<string, boolean>;
  completedQuizIds: Record<string, boolean>;
  answers: StudentAnswer[];
  smsLogs: SmsLog[];
}

const STORAGE_KEY = 'graminsms_pages_state_v1';

const INITIAL_STATE: AppState = {
  teacherPassword: 'demo1234',
  students: [
    {id: 1, name: 'Asha Devi', username: 'asha.devi', email: 'asha.devi@demo.graminsms.edu', phone: '+919876500001', grade: 'Grade 8', village: 'Rampur', password: 'demo1234'},
    {id: 2, name: 'Ravi Kumar', username: 'ravi.kumar', email: 'ravi.kumar@demo.graminsms.edu', phone: '+919876500002', grade: 'Grade 8', village: 'Sundarpur', password: 'demo1234'},
    {id: 3, name: 'Meena Kumari', username: 'meena.kumari', email: 'meena.kumari@demo.graminsms.edu', phone: '+919876500003', grade: 'Grade 8', village: 'Kisanpur', password: 'demo1234'},
    {id: 4, name: 'Suresh Patel', username: 'suresh.patel', email: 'suresh.patel@demo.graminsms.edu', phone: '+919876500004', grade: 'Grade 8', village: 'Devgarh', password: 'demo1234'},
    {id: 5, name: 'Kavita Verma', username: 'kavita.verma', email: 'kavita.verma@demo.graminsms.edu', phone: '+919876500005', grade: 'Grade 8', village: 'Anandpur', password: 'demo1234'},
  ],
  quizzes: [
    {
      id: 1,
      title: 'Rural Science & Digital Basics',
      subject: 'Environmental Science',
      difficulty: 'Easy',
      durationMinutes: 15,
      status: 'Published',
      questions: [
        {id: 1, order: 1, text: 'Which gas do plants absorb during photosynthesis?', optionA: 'Oxygen', optionB: 'Carbon Dioxide', optionC: 'Nitrogen', optionD: 'Hydrogen', correct: 'B', type: 'MCQ', explanation: 'Plants take in carbon dioxide through leaf stomata.', marks: 1},
        {id: 2, order: 2, text: 'Which device works without mobile internet for SMS quizzes?', optionA: 'Smartwatch', optionB: 'Feature Phone', optionC: 'Tablet', optionD: 'VR Headset', correct: 'B', type: 'MCQ', explanation: 'Basic GSM feature phones send and receive standard SMS without data.', marks: 1},
        {id: 3, order: 3, text: 'What is the boiling point of pure water at sea level?', optionA: '50 C', optionB: '80 C', optionC: '100 C', optionD: '120 C', correct: 'C', type: 'MCQ', explanation: 'Water boils at 100 degrees Celsius at standard atmospheric pressure.', marks: 1},
        {id: 4, order: 4, text: 'Which renewable energy source uses sunlight panels?', optionA: 'Coal', optionB: 'Solar', optionC: 'Diesel', optionD: 'Kerosene', correct: 'B', type: 'MCQ', explanation: 'Photovoltaic solar panels convert sunlight directly into electricity.', marks: 1},
        {id: 5, order: 5, text: 'What is the maximum length of one standard SMS message?', optionA: '80 chars', optionB: '120 chars', optionC: '160 chars', optionD: '500 chars', correct: 'C', type: 'MCQ', explanation: 'Standard 7-bit GSM SMS messages hold up to 160 characters.', marks: 1},
      ],
    },
  ],
  assignedQuizIds: {'1:1': true, '1:2': true, '1:3': true, '1:4': true, '1:5': true},
  completedQuizIds: {'1:1': true, '1:2': true, '1:3': true},
  answers: [
    {quizId: 1, studentId: 1, questionId: 1, selected: 'B', isCorrect: true},
    {quizId: 1, studentId: 1, questionId: 2, selected: 'B', isCorrect: true},
    {quizId: 1, studentId: 1, questionId: 3, selected: 'C', isCorrect: true},
    {quizId: 1, studentId: 1, questionId: 4, selected: 'B', isCorrect: true},
    {quizId: 1, studentId: 1, questionId: 5, selected: 'A', isCorrect: false},
    {quizId: 1, studentId: 2, questionId: 1, selected: 'B', isCorrect: true},
    {quizId: 1, studentId: 2, questionId: 2, selected: 'B', isCorrect: true},
    {quizId: 1, studentId: 2, questionId: 3, selected: 'C', isCorrect: true},
    {quizId: 1, studentId: 2, questionId: 4, selected: 'B', isCorrect: true},
    {quizId: 1, studentId: 2, questionId: 5, selected: 'C', isCorrect: true},
    {quizId: 1, studentId: 3, questionId: 1, selected: 'B', isCorrect: true},
    {quizId: 1, studentId: 3, questionId: 2, selected: 'A', isCorrect: false},
    {quizId: 1, studentId: 3, questionId: 3, selected: 'C', isCorrect: true},
    {quizId: 1, studentId: 3, questionId: 4, selected: 'A', isCorrect: false},
    {quizId: 1, studentId: 3, questionId: 5, selected: 'C', isCorrect: true},
  ],
  smsLogs: [
    {
      id: 1,
      studentId: 5,
      studentName: 'Kavita Verma',
      phone: '+919876500005',
      direction: 'OUTBOUND',
      message: 'You have received a new quiz. Reply START to begin.',
      chars: 52,
      status: 'Delivered',
      retryCount: 0,
      attempt: 1,
      errorType: '',
      reason: 'Quiz invitation delivered via SIMULATED SMS GATEWAY',
      color: 'green',
      isTest: false,
      createdAt: new Date().toISOString(),
    },
  ],
};

function generateTopicQuestions(topic: string, count: number, difficulty: string, qType: QuestionType): QuestionItem[] {
  const clean = topic.trim() || 'General Science';
  const items: QuestionItem[] = [];
  for (let i = 0; i < count; i++) {
    const id = Date.now() + i;
    if (qType === 'TF') {
      items.push({
        id,
        order: i + 1,
        text: `True or False: Systematic study of ${clean} (${difficulty}) strengthens problem-solving (#${i + 1}).`,
        optionA: 'True',
        optionB: 'False',
        optionC: '',
        optionD: '',
        correct: 'A',
        type: 'TF',
        explanation: `Core concept verification for ${clean}.`,
        marks: 1,
      });
    } else {
      const bank = [
        {t: `In ${clean}, which step ensures reliable results?`, a: 'Validating inputs carefully', b: 'Skipping constraints', c: 'Guessing values', d: 'Ignoring outputs', ans: 'A'},
        {t: `Why is ${clean} important for rural learners (${difficulty})?`, a: 'Removes logic', b: 'Builds practical skills', c: 'Prevents revision', d: 'Requires no practice', ans: 'B'},
        {t: `Which practice improves accuracy when revising ${clean}?`, a: 'Skipping questions', b: 'Ignoring feedback', c: 'Step-by-step checking', d: 'Random replies', ans: 'C'},
      ];
      const pick = bank[i % bank.length];
      items.push({
        id,
        order: i + 1,
        text: i >= bank.length ? `${pick.t} (#${i + 1})` : pick.t,
        optionA: pick.a,
        optionB: pick.b,
        optionC: pick.c,
        optionD: pick.d,
        correct: pick.ans,
        type: 'MCQ',
        explanation: `Grounded revision item for ${clean}.`,
        marks: 1,
      });
    }
  }
  return items;
}

function buildFourErrorRecords(student: StudentRecord): SmsLog[] {
  const now = new Date().toISOString();
  const base = Date.now();
  const overlong =
    'SIMULATED TEST QUIZ QUESTION: Which renewable energy source converts sunlight directly into electricity using photovoltaic silicon panels across rural village microgrids and community schools? Reply A, B, C, or D.';
  return [
    {
      id: base + 1,
      studentId: student.id,
      studentName: student.name,
      phone: '99-INVALID-NUM',
      direction: 'OUTBOUND',
      message: 'You have received a new quiz. Reply START to begin.',
      chars: 52,
      status: 'Failed',
      retryCount: 0,
      attempt: 1,
      errorType: 'Invalid Phone Number',
      reason: 'SMS Failed: Invalid phone number. Please check the student contact details.',
      color: 'red',
      isTest: true,
      createdAt: now,
    },
    {
      id: base + 2,
      studentId: student.id,
      studentName: student.name,
      phone: student.phone,
      direction: 'OUTBOUND',
      message: 'Q1/5: Which gas do plants absorb during photosynthesis? A)Oxygen B)CO2 C)Nitrogen D)Hydrogen',
      chars: 91,
      status: 'Failed',
      retryCount: 1,
      attempt: 2,
      errorType: 'Network Unavailable',
      reason: 'SMS Failed: Network unavailable. The system is attempting one retry.',
      color: 'red',
      isTest: true,
      createdAt: now,
    },
    {
      id: base + 3,
      studentId: student.id,
      studentName: student.name,
      phone: student.phone,
      direction: 'OUTBOUND',
      message: 'Q2/5: Which device works without internet for SMS quizzes? A)Watch B)Feature Phone C)Tablet D)VR',
      chars: 96,
      status: 'Delayed / Failed',
      retryCount: 1,
      attempt: 2,
      errorType: 'Message Delivery Timeout',
      reason: 'SMS Delayed: Delivery confirmation timed out. Please check the gateway status.',
      color: 'yellow',
      isTest: true,
      createdAt: now,
    },
    {
      id: base + 4,
      studentId: student.id,
      studentName: student.name,
      phone: student.phone,
      direction: 'OUTBOUND',
      message: `[BLOCKED ${overlong.length}/160 chars] ${overlong.slice(0, 110)}...`,
      chars: overlong.length,
      status: 'Failed',
      retryCount: 0,
      attempt: 1,
      errorType: 'Message Too Long',
      reason: 'SMS Failed: Message exceeds 160 characters. Please shorten the message.',
      color: 'red',
      isTest: true,
      createdAt: now,
    },
  ];
}

export default function App() {
  const [state, setState] = useState<AppState>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) return JSON.parse(saved) as AppState;
    } catch {
      // ignore storage error
    }
    return INITIAL_STATE;
  });

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch {
      // ignore storage error
    }
  }, [state]);

  // Auth Session State
  const [session, setSession] = useState<{role: Role; name: string; studentId?: number} | null>(null);
  const [loginRole, setLoginRole] = useState<Role>('teacher');
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [showPass, setShowPass] = useState(false);
  const [loginError, setLoginError] = useState('');
  const [loginSuccess, setLoginSuccess] = useState('');
  const [showForgot, setShowForgot] = useState(false);
  const [forgotVerify, setForgotVerify] = useState('');
  const [forgotNewPass, setForgotNewPass] = useState('');

  // Teacher Dashboard State
  const [topicInput, setTopicInput] = useState('Computer Networks');
  const [numQuestions, setNumQuestions] = useState(3);
  const [difficulty, setDifficulty] = useState('Medium');
  const [questionType, setQuestionType] = useState<QuestionType>('MCQ');
  const [selectedQuizId, setSelectedQuizId] = useState<number>(1);
  const [teacherBanner, setTeacherBanner] = useState('');
  const [newStuName, setNewStuName] = useState('');
  const [newStuPhone, setNewStuPhone] = useState('');
  const [testStudentId, setTestStudentId] = useState<number>(5);

  // Student Dashboard State
  const [activeStudentQuizId, setActiveStudentQuizId] = useState<number | null>(null);
  const [selectedOption, setSelectedOption] = useState<string>('');
  const [runnerFeedback, setRunnerFeedback] = useState<{ok: boolean; msg: string} | null>(null);
  const [smsInput, setSmsInput] = useState('');

  const selectedQuiz = useMemo(
    () => state.quizzes.find((q) => q.id === selectedQuizId) || state.quizzes[0],
    [state.quizzes, selectedQuizId],
  );

  const handleLoginSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError('');
    setLoginSuccess('');
    const idClean = identifier.trim().toLowerCase();
    if (!idClean || !password) {
      setLoginError('Please enter Email / Username and Password.');
      return;
    }
    if (loginRole === 'teacher') {
      if ((idClean === 'teacher@graminsms.edu' || idClean === 'prof. ananya sharma') && password === state.teacherPassword) {
        setSession({role: 'teacher', name: 'Prof. Ananya Sharma'});
      } else {
        setLoginError('Invalid Teacher credentials or wrong role selected.');
      }
      return;
    }
    const stu = state.students.find(
      (s) => s.username.toLowerCase() === idClean || s.email.toLowerCase() === idClean || s.phone === identifier.trim(),
    );
    if (!stu || stu.password !== password) {
      setLoginError('Invalid Student credentials or wrong role selected.');
      return;
    }
    setSession({role: 'student', name: stu.name, studentId: stu.id});
  };

  const handleForgotSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError('');
    setLoginSuccess('');
    if (forgotNewPass.length < 6) {
      setLoginError('New password must be at least 6 characters.');
      return;
    }
    const idClean = identifier.trim().toLowerCase();
    if (loginRole === 'teacher') {
      if (idClean !== 'teacher@graminsms.edu' || forgotVerify.trim().toLowerCase() !== 'rampur public high school') {
        setLoginError('Teacher verification failed (verify email & Rampur Public High School).');
        return;
      }
      setState((prev) => ({...prev, teacherPassword: forgotNewPass}));
      setLoginSuccess('Teacher password updated. You can sign in now.');
      setShowForgot(false);
      return;
    }
    const stu = state.students.find((s) => s.username.toLowerCase() === idClean || s.email.toLowerCase() === idClean);
    if (!stu || !stu.phone.endsWith(forgotVerify.trim())) {
      setLoginError('Student phone verification failed (enter full phone or last 4 digits).');
      return;
    }
    setState((prev) => ({
      ...prev,
      students: prev.students.map((s) => (s.id === stu.id ? {...s, password: forgotNewPass} : s)),
    }));
    setLoginSuccess(`Password updated for ${stu.name}. Sign in with your new password.`);
    setShowForgot(false);
  };

  const handleGenerateTopic = (e: React.FormEvent) => {
    e.preventDefault();
    const qs = generateTopicQuestions(topicInput, numQuestions, difficulty, questionType);
    const newId = Date.now();
    const newQuiz: QuizRecord = {
      id: newId,
      title: `${topicInput.trim() || 'Topic'} (${difficulty} Quiz)`,
      subject: topicInput.trim() || 'General',
      difficulty,
      durationMinutes: 15,
      status: 'Draft',
      questions: qs,
    };
    setState((prev) => ({...prev, quizzes: [newQuiz, ...prev.quizzes]}));
    setSelectedQuizId(newId);
    setTeacherBanner(`Generated Draft quiz "${newQuiz.title}" with ${qs.length} questions. Review and click Approve & Publish.`);
  };

  const handleMaterialUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (!['txt', 'csv', 'pdf', 'docx', 'pptx', 'xlsx'].includes(ext)) {
      setTeacherBanner(`Unsupported file format ".${ext}". Please upload TXT, CSV, PDF, DOCX, PPTX, or XLSX.`);
      return;
    }
    const baseName = file.name.replace(/\.[^.]+$/, '');
    const qs = generateTopicQuestions(baseName, 3, 'Medium', 'MCQ');
    const newId = Date.now();
    const newQuiz: QuizRecord = {
      id: newId,
      title: `Study Quiz: ${file.name}`,
      subject: 'Study Material',
      difficulty: 'Medium',
      durationMinutes: 15,
      status: 'Draft',
      questions: qs,
    };
    setState((prev) => ({...prev, quizzes: [newQuiz, ...prev.quizzes]}));
    setSelectedQuizId(newId);
    setTeacherBanner(`Processed "${file.name}" and generated ${qs.length} draft questions. Approve & Publish when ready.`);
    e.target.value = '';
  };

  const handlePublishSelected = () => {
    if (!selectedQuiz) return;
    setState((prev) => ({
      ...prev,
      quizzes: prev.quizzes.map((q) => (q.id === selectedQuiz.id ? {...q, status: 'Published'} : q)),
    }));
    setTeacherBanner(`"${selectedQuiz.title}" approved and published!`);
  };

  const handleSendQuizToStudents = () => {
    if (!selectedQuiz || selectedQuiz.status === 'Draft') {
      setTeacherBanner('Please approve and publish this quiz before sending.');
      return;
    }
    const now = new Date().toISOString();
    const newLogs: SmsLog[] = state.students.map((stu, idx) => ({
      id: Date.now() + idx,
      studentId: stu.id,
      studentName: stu.name,
      phone: stu.phone,
      direction: 'OUTBOUND',
      message: 'You have received a new quiz. Reply START to begin.',
      chars: 52,
      status: 'Delivered',
      retryCount: 0,
      attempt: 1,
      errorType: '',
      reason: 'Delivered via SIMULATED SMS GATEWAY',
      color: 'green',
      isTest: false,
      createdAt: now,
    }));
    const assignMap = {...state.assignedQuizIds};
    state.students.forEach((s) => {
      assignMap[`${selectedQuiz.id}:${s.id}`] = true;
    });
    setState((prev) => ({
      ...prev,
      assignedQuizIds: assignMap,
      smsLogs: [...newLogs, ...prev.smsLogs],
    }));
    setTeacherBanner(`Sent "${selectedQuiz.title}" to ${state.students.length} students via SIMULATED SMS GATEWAY.`);
  };

  const runSmsGatewayTest = (mode: 'success' | 'failure' | 'delayed' | 'all_errors', targetStuId: number) => {
    const stu = state.students.find((s) => s.id === targetStuId) || state.students[0];
    if (!stu) return;
    const now = new Date().toISOString();
    let logsToAdd: SmsLog[] = [];
    if (mode === 'all_errors') {
      logsToAdd = buildFourErrorRecords(stu);
    } else if (mode === 'success') {
      logsToAdd = [
        {
          id: Date.now(),
          studentId: stu.id,
          studentName: stu.name,
          phone: stu.phone,
          direction: 'OUTBOUND',
          message: 'You have received a new quiz. Reply START to begin.',
          chars: 52,
          status: 'Delivered',
          retryCount: 0,
          attempt: 1,
          errorType: '',
          reason: 'SMS Delivered: Test message delivered cleanly within 160 characters.',
          color: 'green',
          isTest: true,
          createdAt: now,
        },
      ];
    } else if (mode === 'failure') {
      logsToAdd = [buildFourErrorRecords(stu)[1]];
    } else {
      logsToAdd = [buildFourErrorRecords(stu)[2]];
    }
    setState((prev) => ({...prev, smsLogs: [...logsToAdd, ...prev.smsLogs]}));
  };

  const resetTestLogs = (onlyStudentId?: number) => {
    setState((prev) => ({
      ...prev,
      smsLogs: prev.smsLogs.filter((l) => !l.isTest || (onlyStudentId !== undefined && l.studentId !== onlyStudentId)),
    }));
  };

  const downloadResultsCsv = () => {
    const lines = ['Student,Phone,Score,Max,Percentage,Status'];
    const q1 = state.quizzes[0];
    state.students.forEach((stu) => {
      const stuAns = state.answers.filter((a) => a.studentId === stu.id && a.quizId === q1.id);
      const score = stuAns.filter((a) => a.isCorrect).length;
      const max = q1.questions.length;
      const pct = max ? Math.round((score / max) * 100) : 0;
      const done = state.completedQuizIds[`${q1.id}:${stu.id}`] ? 'Completed' : stuAns.length > 0 ? 'In Progress' : 'Assigned';
      lines.push(`"${stu.name}","${stu.phone}",${score},${max},${pct}%,"${done}"`);
    });
    const blob = new Blob([lines.join('\n')], {type: 'text/csv;charset=utf-8;'});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'graminsms_quiz_report.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  // =========================================================================
  // 1. FIRST LOGIN PAGE
  // =========================================================================
  if (!session) {
    return (
      <div className="min-h-screen bg-[#f7faf8] text-[#1f2933]">
        <header className="sticky top-0 z-30 border-b border-[#d8e4dc] bg-white">
          <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
            <span className="text-lg font-bold tracking-tight text-[#1b4332]">Smart Learning – SMS Quiz Service</span>
            <span className="rounded bg-[#edf7ef] px-3 py-1 font-mono text-xs font-bold text-[#1b4332]">
              SIMULATED SMS GATEWAY
            </span>
          </div>
        </header>

        <main className="mx-auto grid max-w-6xl gap-10 px-6 py-12 lg:grid-cols-2 lg:items-start">
          <div>
            <div className="mb-3 font-mono text-xs font-bold uppercase tracking-wider text-[#2d6a4f]">
              Challenge 02 · Rural &amp; Low-Bandwidth Learning
            </div>
            <h1 className="mb-4 text-4xl font-bold leading-tight text-[#1b4332]">
              Smart Learning – SMS Quiz Service
            </h1>
            <p className="mb-6 text-base leading-relaxed text-[#52606d]">
              Distribute 160-character multiple-choice quizzes over a <strong>SIMULATED SMS GATEWAY</strong> for
              feature-phone learners, review automated questions, test SMS error handling, and track student progress.
            </p>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <div className="rounded-lg border border-[#d8e4dc] bg-white p-4">
                <div className="text-2xl font-bold text-[#1b4332]">{state.students.length}</div>
                <div className="text-xs text-[#52606d]">Students</div>
              </div>
              <div className="rounded-lg border border-[#d8e4dc] bg-white p-4">
                <div className="text-2xl font-bold text-[#1b4332]">{state.quizzes.length}</div>
                <div className="text-xs text-[#52606d]">Quizzes</div>
              </div>
              <div className="rounded-lg border border-[#d8e4dc] bg-white p-4">
                <div className="text-2xl font-bold text-[#1b4332]">{state.smsLogs.length}</div>
                <div className="text-xs text-[#52606d]">SMS Logs</div>
              </div>
              <div className="rounded-lg border border-[#d8e4dc] bg-white p-4">
                <div className="text-2xl font-bold text-[#1b4332]">160c</div>
                <div className="text-xs text-[#52606d]">GSM Limit</div>
              </div>
            </div>
          </div>

          <section className="rounded-2xl border border-[#b7cbbd] bg-white p-7 shadow-sm">
            <div className="mb-5 border-b border-[#d8e4dc] pb-4">
              <h2 className="text-xl font-bold text-[#1b4332]">Sign In</h2>
              <p className="text-xs text-[#52606d]">Select your role to open Teacher Dashboard or Student Dashboard.</p>
            </div>

            {loginError && (
              <div className="mb-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{loginError}</div>
            )}
            {loginSuccess && (
              <div className="mb-4 rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
                {loginSuccess}
              </div>
            )}

            <div className="mb-4 grid grid-cols-2 gap-2 rounded-md border border-[#d8e4dc] bg-[#f7faf8] p-1">
              <button
                type="button"
                onClick={() => {
                  setLoginRole('teacher');
                  setLoginError('');
                }}
                className={`rounded py-2 text-sm font-semibold ${
                  loginRole === 'teacher' ? 'bg-[#1b4332] text-white' : 'text-[#52606d]'
                }`}
              >
                Teacher
              </button>
              <button
                type="button"
                onClick={() => {
                  setLoginRole('student');
                  setLoginError('');
                }}
                className={`rounded py-2 text-sm font-semibold ${
                  loginRole === 'student' ? 'bg-[#1b4332] text-white' : 'text-[#52606d]'
                }`}
              >
                Student
              </button>
            </div>

            <form onSubmit={handleLoginSubmit} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#1f2933]">Email / Username</label>
                <input
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  placeholder={loginRole === 'teacher' ? 'teacher@graminsms.edu' : 'kavita.verma'}
                  className="w-full rounded-md border border-[#b7cbbd] px-3 py-2 text-sm"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-[#1f2933]">Password</label>
                <div className="flex gap-2">
                  <input
                    type={showPass ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter password"
                    className="w-full rounded-md border border-[#b7cbbd] px-3 py-2 text-sm"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPass((v) => !v)}
                    className="flex items-center gap-1 rounded-md border border-[#b7cbbd] bg-[#edf7ef] px-3 text-xs font-semibold text-[#1b4332]"
                  >
                    {showPass ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    {showPass ? 'Hide' : 'Show'}
                  </button>
                </div>
              </div>

              <div className="flex items-center justify-between text-xs">
                <button
                  type="button"
                  onClick={() => setShowForgot((v) => !v)}
                  className="font-semibold text-[#2d6a4f] underline"
                >
                  Forgot Password?
                </button>
                <span className="text-[#52606d]">Role-guarded access</span>
              </div>

              <button type="submit" className="w-full rounded-md bg-[#1b4332] py-2.5 text-sm font-semibold text-white hover:bg-[#143326]">
                Login to {loginRole === 'teacher' ? 'Teacher' : 'Student'} Dashboard
              </button>
            </form>

            {showForgot && (
              <form onSubmit={handleForgotSubmit} className="mt-4 space-y-3 border-t border-[#d8e4dc] pt-4">
                <div className="text-sm font-bold text-[#1b4332]">Reset Forgotten Password</div>
                <input
                  value={forgotVerify}
                  onChange={(e) => setForgotVerify(e.target.value)}
                  placeholder={loginRole === 'teacher' ? 'School: Rampur Public High School' : 'Last 4 phone digits: e.g. 0005'}
                  className="w-full rounded-md border border-[#b7cbbd] px-3 py-2 text-sm"
                />
                <input
                  type="password"
                  value={forgotNewPass}
                  onChange={(e) => setForgotNewPass(e.target.value)}
                  placeholder="New password (min 6 chars)"
                  className="w-full rounded-md border border-[#b7cbbd] px-3 py-2 text-sm"
                />
                <button type="submit" className="w-full rounded-md bg-[#d8f3dc] py-2 text-xs font-bold text-[#1b4332]">
                  Update Password
                </button>
              </form>
            )}

            <div className="mt-5 rounded-md border border-[#d8e4dc] bg-[#edf7ef] p-4">
              <div className="mb-2 text-xs font-bold text-[#1b4332]">Demo Login for Quick Testing</div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setSession({role: 'teacher', name: 'Prof. Ananya Sharma'})}
                  className="rounded border border-[#b7cbbd] bg-[#d8f3dc] py-2 text-xs font-bold text-[#1b4332]"
                >
                  Demo Teacher
                </button>
                <button
                  type="button"
                  onClick={() => setSession({role: 'student', name: 'Kavita Verma', studentId: 5})}
                  className="rounded border border-[#b7cbbd] bg-white py-2 text-xs font-bold text-[#1b4332]"
                >
                  Demo Student
                </button>
              </div>
              <div className="mt-2 font-mono text-[11px] text-[#52606d]">
                Teacher: teacher@graminsms.edu / demo1234 · Student: kavita.verma / demo1234
              </div>
            </div>
          </section>
        </main>
      </div>
    );
  }

  // =========================================================================
  // 2. TEACHER DASHBOARD
  // =========================================================================
  if (session.role === 'teacher') {
    const testLogs = state.smsLogs.filter((l) => l.isTest);
    const activeQuiz = state.quizzes[0];
    return (
      <div className="min-h-screen bg-[#f7faf8] text-[#1f2933]">
        <header className="sticky top-0 z-30 border-b border-[#d8e4dc] bg-white">
          <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
            <span className="font-bold text-[#1b4332]">Smart Learning – Teacher Dashboard</span>
            <div className="flex items-center gap-3">
              <span className="hidden rounded bg-[#edf7ef] px-2.5 py-1 font-mono text-xs font-bold text-[#1b4332] sm:inline">
                SIMULATED SMS GATEWAY
              </span>
              <button
                type="button"
                onClick={() => setSession(null)}
                className="flex items-center gap-1 rounded border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
              >
                <LogOut className="h-3.5 w-3.5" /> Sign Out
              </button>
            </div>
          </div>
        </header>

        <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
          {teacherBanner && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">{teacherBanner}</div>
          )}

          {/* Overview KPIs */}
          <section className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <div className="rounded-xl border border-[#d8e4dc] bg-white p-4">
              <div className="text-xs text-[#52606d]">Total Students</div>
              <div className="text-2xl font-bold text-[#1b4332]">{state.students.length}</div>
            </div>
            <div className="rounded-xl border border-[#d8e4dc] bg-white p-4">
              <div className="text-xs text-[#52606d]">Quizzes</div>
              <div className="text-2xl font-bold text-[#1b4332]">{state.quizzes.length}</div>
            </div>
            <div className="rounded-xl border border-[#d8e4dc] bg-white p-4">
              <div className="text-xs text-[#52606d]">SMS Logs</div>
              <div className="text-2xl font-bold text-[#1b4332]">{state.smsLogs.length}</div>
            </div>
            <div className="rounded-xl border border-[#d8e4dc] bg-white p-4">
              <div className="text-xs text-[#52606d]">Answers Logged</div>
              <div className="text-2xl font-bold text-[#1b4332]">{state.answers.length}</div>
            </div>
          </section>

          {/* Generate Quiz by Topic + Upload Study Material */}
          <div className="grid gap-6 md:grid-cols-2">
            <form onSubmit={handleGenerateTopic} className="rounded-xl border border-[#d8e4dc] bg-white p-5">
              <h2 className="mb-3 flex items-center gap-2 text-lg font-bold text-[#1b4332]">
                <BookOpen className="h-5 w-5" /> Generate Quiz by Topic
              </h2>
              <div className="space-y-3">
                <input
                  value={topicInput}
                  onChange={(e) => setTopicInput(e.target.value)}
                  placeholder="Enter topic (e.g., Computer Networks)"
                  className="w-full rounded border border-[#b7cbbd] px-3 py-2 text-sm"
                />
                <div className="grid grid-cols-3 gap-2">
                  <select value={numQuestions} onChange={(e) => setNumQuestions(Number(e.target.value))} className="rounded border border-[#b7cbbd] px-2 py-2 text-xs">
                    <option value={3}>3 Questions</option>
                    <option value={5}>5 Questions</option>
                  </select>
                  <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)} className="rounded border border-[#b7cbbd] px-2 py-2 text-xs">
                    <option value="Easy">Easy</option>
                    <option value="Medium">Medium</option>
                    <option value="Hard">Hard</option>
                  </select>
                  <select value={questionType} onChange={(e) => setQuestionType(e.target.value as QuestionType)} className="rounded border border-[#b7cbbd] px-2 py-2 text-xs">
                    <option value="MCQ">MCQ</option>
                    <option value="TF">True / False</option>
                  </select>
                </div>
                <button type="submit" className="w-full rounded bg-[#1b4332] py-2 text-sm font-semibold text-white">
                  Generate Questions
                </button>
              </div>
            </form>

            <div className="rounded-xl border border-[#d8e4dc] bg-white p-5">
              <h2 className="mb-3 flex items-center gap-2 text-lg font-bold text-[#1b4332]">
                <Upload className="h-5 w-5" /> Upload Study Material
              </h2>
              <p className="mb-3 text-xs text-[#52606d]">Supported: PDF, DOCX, PPTX, TXT, CSV, XLSX</p>
              <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed border-[#b7cbbd] bg-[#edf7ef] p-6 text-center">
                <span className="text-sm font-bold text-[#1b4332]">Choose Study File to Generate Draft Quiz</span>
                <input type="file" onChange={handleMaterialUpload} className="hidden" />
              </label>
            </div>
          </div>

          {/* Preview, Approve & Send Quiz */}
          {selectedQuiz && (
            <section className="rounded-xl border border-[#d8e4dc] bg-white p-5">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-[#d8e4dc] pb-3">
                <div>
                  <h2 className="text-lg font-bold text-[#1b4332]">Review, Approve &amp; Send Quiz</h2>
                  <select
                    value={selectedQuiz.id}
                    onChange={(e) => setSelectedQuizId(Number(e.target.value))}
                    className="mt-1 rounded border border-[#b7cbbd] px-2 py-1 text-xs"
                  >
                    {state.quizzes.map((q) => (
                      <option key={q.id} value={q.id}>
                        {q.title} ({q.status})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={handlePublishSelected}
                    className="rounded bg-[#2d6a4f] px-3 py-1.5 text-xs font-semibold text-white"
                  >
                    Approve and Publish
                  </button>
                  <button
                    type="button"
                    onClick={handleSendQuizToStudents}
                    className="flex items-center gap-1 rounded bg-[#1b4332] px-3 py-1.5 text-xs font-semibold text-white"
                  >
                    <Send className="h-3.5 w-3.5" /> Send Quiz (SMS)
                  </button>
                </div>
              </div>
              <div className="space-y-2">
                {selectedQuiz.questions.map((q) => (
                  <div key={q.id} className="rounded border border-[#d8e4dc] bg-[#f7faf8] p-3 text-sm">
                    <div className="font-semibold text-[#1b4332]">
                      Q{q.order}. {q.text}
                    </div>
                    <div className="mt-1 text-xs text-[#52606d]">
                      A) {q.optionA} · B) {q.optionB}
                      {q.optionC ? ` · C) ${q.optionC} · D) ${q.optionD}` : ''} · <strong>Answer: {q.correct}</strong>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Manage Students & Performance */}
          <div className="grid gap-6 md:grid-cols-2">
            <section className="rounded-xl border border-[#d8e4dc] bg-white p-5">
              <h2 className="mb-3 flex items-center gap-2 text-lg font-bold text-[#1b4332]">
                <Users className="h-5 w-5" /> Manage Students
              </h2>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!newStuName.trim() || !newStuPhone.trim()) return;
                  const uname = newStuName.trim().toLowerCase().replace(/[^a-z0-9]+/g, '.');
                  setState((prev) => ({
                    ...prev,
                    students: [
                      ...prev.students,
                      {
                        id: Date.now(),
                        name: newStuName.trim(),
                        username: uname,
                        email: `${uname}@demo.graminsms.edu`,
                        phone: newStuPhone.trim(),
                        grade: 'Grade 8',
                        village: 'Rampur',
                        password: 'demo1234',
                      },
                    ],
                  }));
                  setNewStuName('');
                  setNewStuPhone('');
                }}
                className="mb-3 flex gap-2"
              >
                <input value={newStuName} onChange={(e) => setNewStuName(e.target.value)} placeholder="Student name" className="w-full rounded border border-[#b7cbbd] px-2 py-1.5 text-xs" />
                <input value={newStuPhone} onChange={(e) => setNewStuPhone(e.target.value)} placeholder="+9198..." className="w-full rounded border border-[#b7cbbd] px-2 py-1.5 text-xs" />
                <button type="submit" className="rounded bg-[#1b4332] px-3 py-1.5 text-xs font-semibold text-white">Add</button>
              </form>
              <div className="space-y-1.5 text-xs">
                {state.students.map((s) => (
                  <div key={s.id} className="flex justify-between rounded border border-[#d8e4dc] px-3 py-2">
                    <span><strong>{s.name}</strong> ({s.username})</span>
                    <span className="font-mono text-[#52606d]">{s.phone}</span>
                  </div>
                ))}
              </div>
            </section>

            <section className="rounded-xl border border-[#d8e4dc] bg-white p-5">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-lg font-bold text-[#1b4332]">Student Performance</h2>
                <button onClick={downloadResultsCsv} type="button" className="flex items-center gap-1 rounded border border-[#b7cbbd] px-2.5 py-1 text-xs font-semibold text-[#1b4332]">
                  <Download className="h-3.5 w-3.5" /> Download CSV
                </button>
              </div>
              <div className="space-y-1.5 text-xs">
                {activeQuiz &&
                  state.students.map((s) => {
                    const ans = state.answers.filter((a) => a.studentId === s.id && a.quizId === activeQuiz.id);
                    const score = ans.filter((a) => a.isCorrect).length;
                    return (
                      <div key={s.id} className="flex justify-between rounded border border-[#d8e4dc] px-3 py-2">
                        <span>{s.name}</span>
                        <span className="font-mono font-bold text-[#1b4332]">
                          {score}/{activeQuiz.questions.length} ({Math.round((score / activeQuiz.questions.length) * 100)}%)
                        </span>
                      </div>
                    );
                  })}
              </div>
            </section>
          </div>

          {/* SMS Gateway Testing (4 Required Error Cases) */}
          <section className="rounded-xl border border-[#d8e4dc] bg-white p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-[#d8e4dc] pb-3">
              <div>
                <h2 className="text-lg font-bold text-[#1b4332]">SMS Gateway Testing</h2>
                <p className="text-xs text-[#52606d]">Simulate delivery success, failure, delayed confirmation, and all 4 error cases safely.</p>
              </div>
              <select value={testStudentId} onChange={(e) => setTestStudentId(Number(e.target.value))} className="rounded border border-[#b7cbbd] px-2 py-1.5 text-xs">
                {state.students.map((s) => (
                  <option key={s.id} value={s.id}>{s.name} ({s.phone})</option>
                ))}
              </select>
            </div>
            <div className="mb-4 flex flex-wrap gap-2">
              <button type="button" onClick={() => runSmsGatewayTest('success', testStudentId)} className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white">Test Successful SMS</button>
              <button type="button" onClick={() => runSmsGatewayTest('failure', testStudentId)} className="rounded border border-red-300 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-800">Simulate SMS Failure</button>
              <button type="button" onClick={() => runSmsGatewayTest('delayed', testStudentId)} className="rounded border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800">Simulate Delayed SMS</button>
              <button type="button" onClick={() => runSmsGatewayTest('all_errors', testStudentId)} className="rounded bg-[#1b4332] px-3 py-1.5 text-xs font-semibold text-white">Simulate All Error Cases</button>
              <button type="button" onClick={() => resetTestLogs()} className="rounded border border-[#b7cbbd] px-3 py-1.5 text-xs font-semibold text-[#52606d]">Reset Test Logs</button>
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              {testLogs.slice(0, 8).map((log) => (
                <div
                  key={log.id}
                  className={`rounded border p-3 text-xs ${
                    log.color === 'green'
                      ? 'border-emerald-300 bg-emerald-50 text-emerald-900'
                      : log.color === 'yellow'
                      ? 'border-amber-300 bg-amber-50 text-amber-900'
                      : 'border-red-300 bg-red-50 text-red-900'
                  }`}
                >
                  <div className="mb-1 flex items-center justify-between font-bold">
                    <span>{log.errorType || 'Success Test'} · {log.studentName}</span>
                    <span>{log.status} (Retry: {log.retryCount})</span>
                  </div>
                  <div>{log.reason}</div>
                </div>
              ))}
            </div>
          </section>
        </main>
      </div>
    );
  }

  // =========================================================================
  // 3. STUDENT DASHBOARD + FEATURE-PHONE SMS SIMULATOR + SMS ERROR TESTING
  // =========================================================================
  const currentStudent = state.students.find((s) => s.id === session.studentId) || state.students[4] || state.students[0];
  const publishedQuizzes = state.quizzes.filter((q) => q.status === 'Published');
  const activeQuiz = publishedQuizzes.find((q) => q.id === activeStudentQuizId) || null;
  const studentTestLogs = state.smsLogs.filter((l) => l.isTest && l.studentId === currentStudent.id);
  const studentInboxLogs = state.smsLogs.filter((l) => !l.isTest && l.studentId === currentStudent.id);

  const getQuizAnswers = (quizId: number) =>
    state.answers.filter((a) => a.studentId === currentStudent.id && a.quizId === quizId);

  const handleSubmitQuestion = () => {
    if (!activeQuiz || !selectedOption) return;
    const answered = getQuizAnswers(activeQuiz.id);
    const nextQ = activeQuiz.questions.find((q) => !answered.some((a) => a.questionId === q.id));
    if (!nextQ) return;
    const isOk = selectedOption === nextQ.correct;
    const newAns: StudentAnswer = {quizId: activeQuiz.id, studentId: currentStudent.id, questionId: nextQ.id, selected: selectedOption, isCorrect: isOk};
    const nowDone = answered.length + 1 >= activeQuiz.questions.length;
    setState((prev) => ({
      ...prev,
      answers: [...prev.answers, newAns],
      completedQuizIds: nowDone ? {...prev.completedQuizIds, [`${activeQuiz.id}:${currentStudent.id}`]: true} : prev.completedQuizIds,
      smsLogs: [
        {
          id: Date.now(),
          studentId: currentStudent.id,
          studentName: currentStudent.name,
          phone: currentStudent.phone,
          direction: 'OUTBOUND',
          message: isOk ? 'Correct! Your answer has been recorded successfully.' : `Incorrect. Correct answer: ${nextQ.correct}. Your answer has been recorded successfully.`,
          chars: 64,
          status: 'Delivered',
          retryCount: 0,
          attempt: 1,
          errorType: '',
          reason: 'Automated feedback SMS',
          color: 'green',
          isTest: false,
          createdAt: new Date().toISOString(),
        },
        ...prev.smsLogs,
      ],
    }));
    setRunnerFeedback({
      ok: isOk,
      msg: isOk ? `Correct! ${nextQ.explanation}` : `Incorrect. Correct answer: ${nextQ.correct}. ${nextQ.explanation}`,
    });
    setSelectedOption('');
  };

  const handlePhoneSmsSubmit = (cmdText: string) => {
    const clean = cmdText.trim();
    if (!clean) return;
    const targetQuiz = publishedQuizzes[0];
    const now = new Date().toISOString();
    const inbound: SmsLog = {
      id: Date.now(),
      studentId: currentStudent.id,
      studentName: currentStudent.name,
      phone: currentStudent.phone,
      direction: 'INBOUND',
      message: clean,
      chars: clean.length,
      status: 'Delivered',
      retryCount: 0,
      attempt: 1,
      errorType: '',
      reason: 'Inbound SMS',
      color: 'green',
      isTest: false,
      createdAt: now,
    };
    const norm = clean.toUpperCase();
    let replyMsg = "Invalid reply. Send START or reply A, B, C, or D.";
    let extraAnswers: StudentAnswer[] = [];
    if (targetQuiz) {
      const answered = getQuizAnswers(targetQuiz.id);
      const nextQ = targetQuiz.questions.find((q) => !answered.some((a) => a.questionId === q.id));
      if (norm === 'START') {
        replyMsg = nextQ
          ? `Q${nextQ.order}/${targetQuiz.questions.length}: ${nextQ.text} A)${nextQ.optionA} B)${nextQ.optionB} C)${nextQ.optionC} D)${nextQ.optionD}`.slice(0, 160)
          : `Quiz completed. Your score is available. Score: ${answered.filter((a) => a.isCorrect).length}/${targetQuiz.questions.length}`;
      } else if (['A', 'B', 'C', 'D'].includes(norm) && nextQ) {
        const isOk = norm === nextQ.correct;
        extraAnswers = [{quizId: targetQuiz.id, studentId: currentStudent.id, questionId: nextQ.id, selected: norm, isCorrect: isOk}];
        replyMsg = isOk ? 'Correct! Your answer has been recorded successfully.' : `Incorrect. Correct answer: ${nextQ.correct}. Your answer has been recorded successfully.`;
      }
    }
    const outbound: SmsLog = {
      id: Date.now() + 1,
      studentId: currentStudent.id,
      studentName: currentStudent.name,
      phone: currentStudent.phone,
      direction: 'OUTBOUND',
      message: replyMsg,
      chars: replyMsg.length,
      status: 'Delivered',
      retryCount: 0,
      attempt: 1,
      errorType: '',
      reason: 'Automated reply',
      color: 'green',
      isTest: false,
      createdAt: now,
    };
    setState((prev) => ({
      ...prev,
      answers: [...prev.answers, ...extraAnswers],
      smsLogs: [outbound, inbound, ...prev.smsLogs],
    }));
    setSmsInput('');
  };

  return (
    <div className="min-h-screen bg-[#f7faf8] text-[#1f2933]">
      <header className="sticky top-0 z-30 border-b border-[#d8e4dc] bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
          <span className="font-bold text-[#1b4332]">Smart Learning – Student Dashboard</span>
          <div className="flex items-center gap-3">
            <span className="font-mono text-xs font-bold text-[#2d6a4f]">
              {currentStudent.name} · STU-{String(currentStudent.id).padStart(3, '0')}
            </span>
            <button
              type="button"
              onClick={() => setSession(null)}
              className="flex items-center gap-1 rounded border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
            >
              <LogOut className="h-3.5 w-3.5" /> Sign Out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
        {/* Available Quizzes */}
        <section className="rounded-xl border border-[#d8e4dc] bg-white p-5">
          <h2 className="mb-3 text-lg font-bold text-[#1b4332]">Available Quizzes</h2>
          <div className="grid gap-4 md:grid-cols-2">
            {publishedQuizzes.map((q) => {
              const ans = getQuizAnswers(q.id);
              const score = ans.filter((a) => a.isCorrect).length;
              const isDone = ans.length >= q.questions.length;
              return (
                <div key={q.id} className="flex flex-col justify-between rounded-lg border border-[#b7cbbd] bg-[#fcfefd] p-4">
                  <div>
                    <div className="font-bold text-[#1b4332]">{q.title}</div>
                    <div className="mt-1 text-xs text-[#52606d]">
                      Progress: {ans.length}/{q.questions.length} · Score: {score}/{q.questions.length} · Status: {isDone ? 'Completed' : ans.length > 0 ? 'In Progress' : 'Available'}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setActiveStudentQuizId(q.id);
                      setRunnerFeedback(null);
                      setSelectedOption('');
                    }}
                    className="mt-3 w-fit rounded bg-[#1b4332] px-4 py-1.5 text-xs font-semibold text-white"
                  >
                    {isDone ? 'View Final Score' : ans.length > 0 ? 'Continue Quiz' : 'Start Quiz'}
                  </button>
                </div>
              );
            })}
          </div>
        </section>

        {/* Interactive Quiz Runner */}
        {activeQuiz && (() => {
          const answered = getQuizAnswers(activeQuiz.id);
          const nextQ = activeQuiz.questions.find((q) => !answered.some((a) => a.questionId === q.id));
          const correctCount = answered.filter((a) => a.isCorrect).length;
          const pct = Math.round((answered.length / activeQuiz.questions.length) * 100);
          return (
            <section className="rounded-xl border border-[#b7cbbd] bg-white p-5">
              <div className="mb-2 flex items-center justify-between">
                <h2 className="text-lg font-bold text-[#1b4332]">{activeQuiz.title}</h2>
                <span className="font-mono text-xs font-bold text-[#2d6a4f]">{answered.length}/{activeQuiz.questions.length} ({pct}%)</span>
              </div>
              <div className="mb-4 h-2.5 w-full overflow-hidden rounded-full bg-[#e6efe9]">
                <div className="h-full bg-[#1b4332]" style={{width: `${pct}%`}} />
              </div>

              {runnerFeedback && (
                <div className={`mb-4 rounded border px-3 py-2 text-sm ${runnerFeedback.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-900' : 'border-red-200 bg-red-50 text-red-900'}`}>
                  {runnerFeedback.msg}
                </div>
              )}

              {nextQ ? (
                <div>
                  <div className="mb-3 font-semibold text-[#1f2933]">
                    Question {nextQ.order} of {activeQuiz.questions.length}: {nextQ.text}
                  </div>
                  <div className="space-y-2">
                    {[
                      {k: 'A', v: nextQ.optionA},
                      {k: 'B', v: nextQ.optionB},
                      ...(nextQ.optionC ? [{k: 'C', v: nextQ.optionC}, {k: 'D', v: nextQ.optionD}] : []),
                    ].map((opt) => (
                      <label
                        key={opt.k}
                        onClick={() => setSelectedOption(opt.k)}
                        className={`flex cursor-pointer items-center gap-2 rounded border px-3 py-2 text-sm ${
                          selectedOption === opt.k ? 'border-[#1b4332] bg-[#d8f3dc] font-semibold' : 'border-[#b7cbbd]'
                        }`}
                      >
                        <input type="radio" checked={selectedOption === opt.k} onChange={() => setSelectedOption(opt.k)} />
                        <span><strong>{opt.k})</strong> {opt.v}</span>
                      </label>
                    ))}
                  </div>
                  <button type="button" onClick={handleSubmitQuestion} className="mt-4 rounded bg-[#1b4332] px-4 py-2 text-sm font-semibold text-white">
                    Submit Answer
                  </button>
                </div>
              ) : (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
                  <strong>Quiz Completed!</strong> Final Score: {correctCount}/{activeQuiz.questions.length} ({Math.round((correctCount / activeQuiz.questions.length) * 100)}%) · Correct: {correctCount} · Incorrect: {activeQuiz.questions.length - correctCount}
                </div>
              )}
            </section>
          );
        })()}

        {/* Feature-Phone SMS Simulator & Student SMS Error Testing */}
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-2xl border-2 border-[#3c4842] bg-[#1b221e] p-5 text-white">
            <div className="mb-3 flex items-center justify-between font-mono text-xs text-[#a9bdb0]">
              <span className="flex items-center gap-1"><Smartphone className="h-4 w-4" /> GRAMIN-105 GSM</span>
              <span>{currentStudent.phone}</span>
            </div>
            <div className="mb-3 rounded bg-[#dce8d5] p-3 text-xs text-[#16241c]">
              <div className="mb-2 rounded bg-[#c7dbc0] py-1 text-center font-mono text-[10px] font-bold">SIMULATED SMS GATEWAY</div>
              <div className="max-h-48 space-y-2 overflow-y-auto">
                {studentInboxLogs.slice().reverse().map((m) => (
                  <div
                    key={m.id}
                    className={`rounded p-2 font-mono ${
                      m.direction === 'INBOUND' ? 'ml-auto max-w-[80%] bg-[#1b4332] text-white' : 'max-w-[92%] border border-[#adc4a6] bg-[#f3f9f0]'
                    }`}
                  >
                    <div>{m.message}</div>
                    <div className="mt-1 text-[10px] opacity-75">{m.chars}/160 chars · {m.status}</div>
                  </div>
                ))}
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handlePhoneSmsSubmit(smsInput);
                }}
                className="mt-3 flex gap-2"
              >
                <input
                  value={smsInput}
                  onChange={(e) => setSmsInput(e.target.value)}
                  placeholder="Type START or A/B/C/D"
                  className="flex-1 rounded border border-[#8fa987] bg-white px-2 py-1 font-mono text-xs"
                />
                <button type="submit" className="rounded bg-[#1b4332] px-3 py-1 font-mono text-xs font-bold text-white">SEND</button>
              </form>
            </div>
            <div className="grid grid-cols-5 gap-2">
              {['START', 'A', 'B', 'C', 'D'].map((cmd) => (
                <button
                  key={cmd}
                  type="button"
                  onClick={() => handlePhoneSmsSubmit(cmd)}
                  className="rounded bg-[#2d6a4f] py-2 font-mono text-xs font-bold text-white hover:bg-[#377f5f]"
                >
                  {cmd}
                </button>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-[#d8e4dc] bg-white p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-bold text-[#1b4332]">SMS Error Testing (Safe)</h2>
              <div className="flex gap-2">
                <button type="button" onClick={() => runSmsGatewayTest('all_errors', currentStudent.id)} className="rounded bg-[#1b4332] px-3 py-1.5 text-xs font-semibold text-white">
                  {studentTestLogs.length > 0 ? 'Test Again' : 'Test SMS Errors'}
                </button>
                <button type="button" onClick={() => resetTestLogs(currentStudent.id)} className="rounded border border-[#b7cbbd] px-3 py-1.5 text-xs font-semibold text-[#52606d]">
                  <RefreshCw className="inline h-3 w-3" /> Clear
                </button>
              </div>
            </div>
            <p className="mb-3 text-xs text-[#52606d]">Triggers all 4 SMS error alerts separately without modifying your quiz score.</p>
            <div className="space-y-2">
              {studentTestLogs.slice(0, 4).map((log) => (
                <div
                  key={log.id}
                  className={`rounded border p-2.5 text-xs ${
                    log.color === 'yellow' ? 'border-amber-300 bg-amber-50 text-amber-900' : 'border-red-300 bg-red-50 text-red-900'
                  }`}
                >
                  <div className="flex items-center justify-between font-bold">
                    <span className="flex items-center gap-1">
                      {log.color === 'yellow' ? <AlertTriangle className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}
                      {log.errorType}
                    </span>
                    <span>{log.status} · Retry: {log.retryCount}</span>
                  </div>
                  <div className="mt-0.5">{log.reason}</div>
                </div>
              ))}
              {studentTestLogs.length === 0 && (
                <div className="flex items-center gap-2 rounded border border-[#d8e4dc] bg-[#f7faf8] p-3 text-xs text-[#52606d]">
                  <ShieldCheck className="h-4 w-4 text-[#2d6a4f]" /> Click <strong>Test SMS Errors</strong> to inspect simulated error alerts.
                </div>
              )}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
