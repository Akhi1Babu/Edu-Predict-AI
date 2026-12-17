import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:http/http.dart' as http;
import 'prediction_dashboard_screen.dart';
import 'recommendation_chat_screen.dart';
import 'quiz_hub_screen.dart';
import 'quiz_attempt_screen.dart';
import 'auth_screen.dart';
import '../services/backend_service.dart';
import '../services/quiz_service.dart';

class StudentHomeScreen extends StatefulWidget {
  const StudentHomeScreen({super.key});

  @override
  State<StudentHomeScreen> createState() => _StudentHomeScreenState();
}

class _StudentHomeScreenState extends State<StudentHomeScreen> {
  final _user = FirebaseAuth.instance.currentUser;
  final _firestore = FirebaseFirestore.instance;
  final _formKey = GlobalKey<FormState>();

  bool _isSaving = false;
  bool _isLoading = true;

  final List<String> _subjects = [
    "Data Structures & Algorithms",
    "Artificial Intelligence",
    "Cloud Computing"
  ];
  String _selectedSubject = "Data Structures & Algorithms";

  double _hoursStudied = 15;
  double _sleepHours = 7;
  int _motivationLevel = 2; // 0=Low, 1=Med, 2=High
  int _extracurriculars = 1; // 0=No, 1=Yes
  int _internetAccess = 1;
  double _physicalActivity = 3;
  int _teacherQuality = 2; // 0=Low, 1=Medium, 2=High, 3=Excellent

  // Student Demographics & Background
  int _age = 20;
  int _accessToResources = 2; // 0=Low, 1=Medium, 2=High
  int _familyIncome = 1; // 0=Low, 1=Medium, 2=High
  int _parentalInvolvement = 2; // 0=Low, 1=Medium, 2=High
  int _learningDisabilities = 0; // 0=No, 1=Yes
  int _parentalEducationLevel = 2; // 0=High School, 1=College, 2=Postgraduate

  Map<String, dynamic> _allSubjectRecords = {};
  List<Map<String, dynamic>> _previousQuizAlerts = [];
  Map<String, dynamic>? _quizOverview;
  bool _isLoadingQuizzes = false;

  @override
  void initState() {
    super.initState();
    _loadInitialData();
    _loadQuizSummary();
  }

  Future<void> _loadQuizSummary() async {
    if (_user == null) return;
    if (mounted) setState(() => _isLoadingQuizzes = true);
    try {
      final overview = await QuizService.fetchSubjectsOverview();
      if (!mounted) return;
      setState(() {
        _quizOverview = overview;
        _previousQuizAlerts =
            (overview['previous_week_alerts'] as List<dynamic>? ?? []).cast<Map<String, dynamic>>();
      });
    } catch (_) {
      // Keep silent if backend is waking up; student can tap Weekly Quizzes to retry
    } finally {
      if (mounted) setState(() => _isLoadingQuizzes = false);
    }
  }

  Future<void> _loadInitialData() async {
    if (_user == null) return;
    try {
      final doc = await _firestore.collection('student_records').doc(_user.uid).get();
      if (doc.exists && mounted) {
        final data = doc.data();
        _allSubjectRecords = data?['subjectRecords'] as Map<String, dynamic>? ?? {};
        final globalInputs = data?['studentInputs'] as Map<String, dynamic>?;

        _updateFormForSubject(_selectedSubject, globalInputs);
      }
    } catch (_) {}
    if (mounted) {
      setState(() => _isLoading = false);
    }
  }

  void _updateFormForSubject(String subject, Map<String, dynamic>? fallbackDemographics) {
    final subjInputs = _allSubjectRecords[subject]?['studentInputs'] as Map<String, dynamic>?;
    setState(() {
      // Subject-specific habits (strictly isolated per subject, fallback to baseline default)
      _hoursStudied = (subjInputs?['Hours_Studied'] ?? 15.0).toDouble();
      _sleepHours = (subjInputs?['Sleep_Hours'] ?? 7.0).toDouble();
      _motivationLevel = subjInputs?['Motivation_Level'] ?? 2;
      _teacherQuality = subjInputs?['Teacher_Quality'] ?? 2;
      _extracurriculars = subjInputs?['Extracurricular_Activities'] ?? 1;
      _physicalActivity = (subjInputs?['Physical_Activity'] ?? 3.0).toDouble();

      // Universal Demographics (persist across subjects)
      final demo = fallbackDemographics ?? subjInputs;
      if (demo != null) {
        _internetAccess = demo['Internet_Access'] ?? _internetAccess;
        _age = (demo['Age'] is int)
            ? demo['Age']
            : int.tryParse(demo['Age']?.toString() ?? '20') ?? _age;
        _accessToResources = demo['Access_to_Resources'] ?? _accessToResources;
        _familyIncome = demo['Family_Income'] ?? _familyIncome;
        _parentalInvolvement = demo['Parental_Involvement'] ?? _parentalInvolvement;
        _learningDisabilities = demo['Learning_Disabilities'] ?? _learningDisabilities;
        _parentalEducationLevel = demo['Parental_Education_Level'] ?? _parentalEducationLevel;
      }
    });
  }

  Future<void> _saveStudentHabits() async {
    if (_user == null) return;
    if (!_formKey.currentState!.validate()) return;
    _formKey.currentState!.save();

    setState(() => _isSaving = true);

    try {
      final studentHabits = {
        'Hours_Studied': _hoursStudied,
        'Sleep_Hours': _sleepHours,
        'Motivation_Level': _motivationLevel,
        'Extracurricular_Activities': _extracurriculars,
        'Physical_Activity': _physicalActivity,
        'Teacher_Quality': _teacherQuality,
      };

      final demographics = {
        'Age': _age,
        'Access_to_Resources': _accessToResources,
        'Family_Income': _familyIncome,
        'Parental_Involvement': _parentalInvolvement,
        'Learning_Disabilities': _learningDisabilities,
        'Parental_Education_Level': _parentalEducationLevel,
        'Internet_Access': _internetAccess,
      };

      final fullStudentInputs = {
        ...studentHabits,
        ...demographics,
      };

      // Keep in-memory cache updated immediately
      _allSubjectRecords[_selectedSubject] = {
        ...?_allSubjectRecords[_selectedSubject],
        'studentInputs': fullStudentInputs,
      };

      // 1. Update Firestore subjectRecords & demographics
      await _firestore.collection('student_records').doc(_user.uid).set({
        'studentId': _user.uid,
        'studentEmail': _user.email,
        'studentInputs': demographics,
        'subjectRecords': {
          _selectedSubject: {
            'studentInputs': fullStudentInputs,
          }
        },
        'lastUpdatedByStudent': FieldValue.serverTimestamp(),
      }, SetOptions(merge: true));

      // 2. Trigger Backend ML Prediction Sync
      final guidelinesDocs = await _firestore.collection('subject_guidelines').get();
      final guidelinesMap = <String, String>{};
      for (final gDoc in guidelinesDocs.docs) {
        final gData = gDoc.data();
        final gText = gData['textContent'] ?? gData['text'];
        if (gText != null && gText.toString().trim().isNotEmpty) {
          guidelinesMap[gDoc.id] = gText.toString().trim();
        }
      }

      final syncUrl = Uri.parse('${BackendService.url}/sync-prediction/${_user.uid}');
      final response = await http.post(
        syncUrl,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'studentInputs': demographics,
          'subjectRecords': {
            _selectedSubject: {
              'studentInputs': fullStudentInputs,
            }
          },
          'subjectGuidelines': guidelinesMap,
        }),
      ).timeout(const Duration(seconds: 30));

      if (response.statusCode == 200) {
        final resJson = jsonDecode(response.body);
        final predictionData = resJson['prediction'];
        if (predictionData != null) {
          await _firestore.collection('student_records').doc(_user.uid).set({
            'prediction': predictionData,
          }, SetOptions(merge: true));
        }
      } else {
        throw Exception('Server returned status ${response.statusCode}');
      }

      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Habits saved for $_selectedSubject! Predictions updated.')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Saved locally. Backend sync notice: $e')),
      );
    } finally {
      if (mounted) setState(() => _isSaving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_user == null) return const AuthScreen();

    return Scaffold(
      backgroundColor: const Color(0xFF15366D),
      appBar: AppBar(
        title: Row(
          children: const [
            Icon(Icons.school, size: 24, color: Colors.white),
            SizedBox(width: 8),
            Text('Student Portal', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18)),
          ],
        ),
        backgroundColor: const Color(0xFF15366D),
        elevation: 0,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            icon: const Icon(Icons.quiz_outlined),
            tooltip: 'Weekly Subject Quizzes',
            onPressed: () async {
              await Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => const QuizHubScreen()),
              );
              _loadQuizSummary();
            },
          ),
          IconButton(
            icon: const Icon(Icons.settings),
            tooltip: 'Configure Backend Server IP',
            onPressed: () => BackendService.showSettingsDialog(context),
          ),
          IconButton(
            icon: const Icon(Icons.logout),
            tooltip: 'Log Out',
            onPressed: () async {
              await FirebaseAuth.instance.signOut();
              if (!context.mounted) return;
              Navigator.of(context).pushReplacement(
                MaterialPageRoute(builder: (_) => const AuthScreen()),
              );
            },
          )
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator(color: Colors.white))
          : StreamBuilder<DocumentSnapshot>(
              stream: _firestore.collection('student_records').doc(_user.uid).snapshots(),
              builder: (context, snapshot) {
                final docData = snapshot.data?.data() as Map<String, dynamic>?;
                if (docData?['subjectRecords'] != null) {
                  _allSubjectRecords = docData!['subjectRecords'] as Map<String, dynamic>;
                }
                final prediction = docData?['prediction'] as Map<String, dynamic>?;
                final subjectPredictions = (prediction?['subjectPredictions'] as Map<String, dynamic>?) ?? {};

                final selectedPred = subjectPredictions[_selectedSubject] as Map<String, dynamic>?;
                final score = selectedPred?['predictedExamScore'] ?? prediction?['predictedExamScore'];
                final scoreNum = (score as num?);
                final recommendations = (selectedPred?['recommendations'] as List<dynamic>?)?.cast<String>() ??
                    (prediction?['recommendations'] as List<dynamic>?)?.cast<String>() ?? [];

                return Container(
                  decoration: const BoxDecoration(
                    gradient: LinearGradient(
                      colors: [Color(0xFF15366D), Color(0xFF1E468A), Color(0xFF2B62B8)],
                      begin: Alignment.topCenter,
                      end: Alignment.bottomCenter,
                    ),
                  ),
                  child: SingleChildScrollView(
                    physics: const BouncingScrollPhysics(),
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        // Top Hero Header Banner matching Login Screen UI
                        Padding(
                          padding: const EdgeInsets.only(bottom: 16),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              // Text Info
                              Expanded(
                                flex: 6,
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    const Text(
                                      'A Smarter\nTomorrow for\nEvery Learner',
                                      style: TextStyle(
                                        color: Colors.white,
                                        fontSize: 22,
                                        fontWeight: FontWeight.w800,
                                        height: 1.15,
                                      ),
                                    ),
                                    const SizedBox(height: 6),
                                    FittedBox(
                                      fit: BoxFit.scaleDown,
                                      alignment: Alignment.centerLeft,
                                      child: const Text(
                                        'Predict  •  Improve  •  Succeed',
                                        style: TextStyle(color: Colors.white70, fontSize: 12, fontWeight: FontWeight.w500),
                                      ),
                                    ),
                                  ],
                                ),
                              ),

                              // Student Graphic & Floating Badges
                              Expanded(
                                flex: 5,
                                child: Container(
                                  height: 120,
                                  decoration: BoxDecoration(
                                    borderRadius: BorderRadius.circular(16),
                                    boxShadow: const [
                                      BoxShadow(color: Colors.black26, blurRadius: 8, offset: Offset(0, 4)),
                                    ],
                                  ),
                                  child: Stack(
                                    children: [
                                      ClipRRect(
                                        borderRadius: BorderRadius.circular(16),
                                        child: Image.asset(
                                          'assets/images/student_illustration.jpg',
                                          height: 120,
                                          width: double.infinity,
                                          fit: BoxFit.cover,
                                          errorBuilder: (ctx, err, stack) => Container(
                                            color: Colors.white24,
                                            child: const Icon(Icons.school, size: 48, color: Colors.white),
                                          ),
                                        ),
                                      ),
                                      Positioned(
                                        top: 6,
                                        right: 6,
                                        child: Column(
                                          crossAxisAlignment: CrossAxisAlignment.end,
                                          children: [
                                            _buildHeaderChip(Icons.menu_book, 'Learn'),
                                            const SizedBox(height: 4),
                                            _buildHeaderChip(Icons.track_changes, 'Track'),
                                            const SizedBox(height: 4),
                                            _buildHeaderChip(Icons.bar_chart, 'Achieve'),
                                          ],
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),

                        // Subject Selection Segment Chips
                        Row(
                          children: _subjects.map((subj) {
                            final isCurrent = subj == _selectedSubject;
                            final subjPred = subjectPredictions[subj] as Map<String, dynamic>?;
                            final sScore = subjPred?['predictedExamScore'];

                            String shortName = subj.contains('Data') ? 'DSA' : subj.contains('Artificial') ? 'AI' : 'Cloud';

                            return Expanded(
                              child: GestureDetector(
                                onTap: () {
                                  setState(() {
                                    _selectedSubject = subj;
                                    _updateFormForSubject(subj, docData?['studentInputs'] as Map<String, dynamic>?);
                                  });
                                },
                                child: Container(
                                  margin: const EdgeInsets.symmetric(horizontal: 4),
                                  padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 8),
                                  decoration: BoxDecoration(
                                    color: isCurrent ? Colors.white : Colors.white.withOpacity(0.18),
                                    borderRadius: BorderRadius.circular(16),
                                    boxShadow: isCurrent
                                        ? [const BoxShadow(color: Colors.black26, blurRadius: 6, offset: Offset(0, 2))]
                                        : [],
                                  ),
                                  child: Column(
                                    children: [
                                      Text(
                                        shortName,
                                        style: TextStyle(
                                          fontWeight: FontWeight.bold,
                                          fontSize: 14,
                                          color: isCurrent ? const Color(0xFF154486) : Colors.white,
                                        ),
                                      ),
                                      const SizedBox(height: 2),
                                      Text(
                                        sScore != null ? '$sScore%' : '--',
                                        style: TextStyle(
                                          fontWeight: FontWeight.w800,
                                          fontSize: 13,
                                          color: isCurrent
                                              ? ((sScore as num?) ?? 100) < 70
                                                  ? Colors.red
                                                  : Colors.green.shade700
                                              : Colors.white70,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            );
                          }).toList(),
                        ),

                        const SizedBox(height: 16),

                        // AI Score Banner Widget
                        Card(
                          elevation: 8,
                          shadowColor: Colors.black26,
                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24)),
                          color: Colors.white,
                          child: Padding(
                            padding: const EdgeInsets.all(20.0),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                  children: [
                                    Expanded(
                                      child: Text(
                                        _selectedSubject,
                                        style: const TextStyle(
                                          color: Color(0xFF154486),
                                          fontSize: 16,
                                          fontWeight: FontWeight.w800,
                                        ),
                                      ),
                                    ),
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                                      decoration: BoxDecoration(
                                        color: (scoreNum ?? 100) < 70
                                            ? Colors.red.shade100
                                            : (scoreNum ?? 100) < 85
                                                ? Colors.amber.shade100
                                                : Colors.green.shade100,
                                        borderRadius: BorderRadius.circular(20),
                                      ),
                                      child: Text(
                                        (scoreNum ?? 100) < 70
                                            ? 'At Risk'
                                            : (scoreNum ?? 100) < 85
                                                ? 'Moderate'
                                                : 'On Track',
                                        style: TextStyle(
                                          color: (scoreNum ?? 100) < 70
                                              ? Colors.red.shade900
                                              : (scoreNum ?? 100) < 85
                                                  ? Colors.amber.shade900
                                                  : Colors.green.shade900,
                                          fontWeight: FontWeight.bold,
                                          fontSize: 12,
                                        ),
                                      ),
                                    )
                                  ],
                                ),
                                const SizedBox(height: 12),
                                Wrap(
                                  alignment: WrapAlignment.spaceBetween,
                                  crossAxisAlignment: WrapCrossAlignment.center,
                                  spacing: 12,
                                  runSpacing: 12,
                                  children: [
                                    Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        const Text('Predicted Score', style: TextStyle(fontSize: 12, color: Colors.grey)),
                                        Text(
                                          score != null ? '$score%' : 'Not Evaluated',
                                          style: const TextStyle(
                                            color: Color(0xFF154486),
                                            fontSize: 32,
                                            fontWeight: FontWeight.w800,
                                          ),
                                        ),
                                      ],
                                    ),
                                    ElevatedButton.icon(
                                      style: ElevatedButton.styleFrom(
                                        backgroundColor: const Color(0xFF154486),
                                        foregroundColor: Colors.white,
                                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                                      ),
                                      icon: const Icon(Icons.analytics_outlined, size: 18),
                                      label: const Text('View Analytics', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
                                      onPressed: () {
                                        final currentSubjData = <String, dynamic>{
                                          'Hours_Studied': _hoursStudied,
                                          'Sleep_Hours': _sleepHours,
                                          'Motivation_Level': _motivationLevel,
                                          'Teacher_Quality': _teacherQuality,
                                          'Internet_Access': _internetAccess,
                                          'Extracurricular_Activities': _extracurriculars,
                                          'Physical_Activity': _physicalActivity,
                                          'Age': _age,
                                          'Access_to_Resources': _accessToResources,
                                          'Family_Income': _familyIncome,
                                          'Parental_Involvement': _parentalInvolvement,
                                          'Learning_Disabilities': _learningDisabilities,
                                          'Parental_Education_Level': _parentalEducationLevel,
                                        };
                                        Navigator.of(context).push(
                                          MaterialPageRoute(
                                            builder: (_) => PredictionDashboardScreen(
                                              score: scoreNum?.toDouble() ?? 0.0,
                                              recommendations: recommendations,
                                              subjectPredictions: subjectPredictions,
                                              studentData: currentSubjData,
                                            ),
                                          ),
                                        );
                                      },
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ),

                        const SizedBox(height: 16),

                        // Previous Week Performance Alerts (hidden cleanly if no previous quiz results)
                        if (_previousQuizAlerts.isNotEmpty) ...[
                          ..._previousQuizAlerts.map(_buildDashboardQuizAlertCard),
                          const SizedBox(height: 8),
                        ],

                        // Weekly Subject Quiz Access Card
                        _buildWeeklyQuizBanner(),

                        const SizedBox(height: 16),
                        Card(
                          elevation: 8,
                          shadowColor: Colors.black26,
                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24)),
                          color: Colors.white,
                          child: Padding(
                            padding: const EdgeInsets.all(22.0),
                            child: Form(
                              key: _formKey,
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      const Icon(Icons.edit_note, color: Color(0xFF154486), size: 24),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: Text(
                                          'Study Habits for $_selectedSubject',
                                          style: const TextStyle(
                                            fontSize: 16,
                                            fontWeight: FontWeight.bold,
                                            color: Color(0xFF154486),
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 16),

                                  // Hours Studied
                                  TextFormField(
                                    key: ValueKey('hours_$_selectedSubject'),
                                    initialValue: _hoursStudied.toString(),
                                    decoration: _buildInputDecoration(
                                      label: 'Hours Studied per Week ($_selectedSubject)',
                                      icon: Icons.timer_outlined,
                                    ),
                                    keyboardType: TextInputType.number,
                                    validator: (val) => val == null || double.tryParse(val) == null ? 'Enter valid hours' : null,
                                    onSaved: (val) => _hoursStudied = double.parse(val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Sleep Hours
                                  TextFormField(
                                    key: ValueKey('sleep_$_selectedSubject'),
                                    initialValue: _sleepHours.toString(),
                                    decoration: _buildInputDecoration(
                                      label: 'Average Sleep Hours per Night',
                                      icon: Icons.bedtime_outlined,
                                    ),
                                    keyboardType: TextInputType.number,
                                    validator: (val) => val == null || double.tryParse(val) == null ? 'Enter valid hours' : null,
                                    onSaved: (val) => _sleepHours = double.parse(val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Motivation Level Dropdown
                                  DropdownButtonFormField<int>(
                                    key: ValueKey('mot_$_selectedSubject'),
                                    isExpanded: true,
                                    value: _motivationLevel,
                                    decoration: _buildInputDecoration(
                                      label: 'Motivation Level',
                                      icon: Icons.psychology_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('Low')),
                                      DropdownMenuItem(value: 1, child: Text('Medium')),
                                      DropdownMenuItem(value: 2, child: Text('High')),
                                    ],
                                    onChanged: (val) => setState(() => _motivationLevel = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Teacher Quality Dropdown
                                  DropdownButtonFormField<int>(
                                    key: ValueKey('tq_$_selectedSubject'),
                                    isExpanded: true,
                                    value: _teacherQuality,
                                    decoration: _buildInputDecoration(
                                      label: 'Teacher Quality Rating',
                                      icon: Icons.star_outline,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('Low')),
                                      DropdownMenuItem(value: 1, child: Text('Average')),
                                      DropdownMenuItem(value: 2, child: Text('High')),
                                      DropdownMenuItem(value: 3, child: Text('Excellent')),
                                    ],
                                    onChanged: (val) => setState(() => _teacherQuality = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Internet Access
                                  DropdownButtonFormField<int>(
                                    key: ValueKey('net_$_selectedSubject'),
                                    isExpanded: true,
                                    value: _internetAccess,
                                    decoration: _buildInputDecoration(
                                      label: 'Internet Access at Home',
                                      icon: Icons.wifi_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('No')),
                                      DropdownMenuItem(value: 1, child: Text('Yes')),
                                    ],
                                    onChanged: (val) => setState(() => _internetAccess = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Extracurriculars
                                  DropdownButtonFormField<int>(
                                    key: ValueKey('extra_$_selectedSubject'),
                                    isExpanded: true,
                                    value: _extracurriculars,
                                    decoration: _buildInputDecoration(
                                      label: 'Extracurricular Activities',
                                      icon: Icons.sports_soccer_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('No')),
                                      DropdownMenuItem(value: 1, child: Text('Yes')),
                                    ],
                                    onChanged: (val) => setState(() => _extracurriculars = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Physical Activity
                                  TextFormField(
                                    key: ValueKey('activity_$_selectedSubject'),
                                    initialValue: _physicalActivity.toString(),
                                    decoration: _buildInputDecoration(
                                      label: 'Physical Activity (Hours/Week)',
                                      icon: Icons.fitness_center_outlined,
                                    ),
                                    keyboardType: TextInputType.number,
                                    validator: (val) => val == null || double.tryParse(val) == null ? 'Enter valid hours' : null,
                                    onSaved: (val) => _physicalActivity = double.parse(val!),
                                  ),
                                  const SizedBox(height: 20),

                                  // Background & Demographics Section Header
                                  Row(
                                    children: const [
                                      Icon(Icons.badge_outlined, color: Color(0xFF154486), size: 22),
                                      SizedBox(width: 8),
                                      Expanded(
                                        child: Text(
                                          'Background & Demographics',
                                          style: TextStyle(
                                            fontSize: 15,
                                            fontWeight: FontWeight.bold,
                                            color: Color(0xFF154486),
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 12),

                                  // Student Age
                                  TextFormField(
                                    key: ValueKey('age_$_selectedSubject'),
                                    initialValue: _age.toString(),
                                    decoration: _buildInputDecoration(
                                      label: 'Student Age (Years)',
                                      icon: Icons.cake_outlined,
                                    ),
                                    keyboardType: TextInputType.number,
                                    validator: (val) {
                                      if (val == null || int.tryParse(val) == null) return 'Enter a valid age';
                                      final a = int.parse(val);
                                      if (a < 10 || a > 60) return 'Age should be between 10 and 60';
                                      return null;
                                    },
                                    onSaved: (val) => _age = int.parse(val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Access to Resources Dropdown (Overflow-Protected)
                                  DropdownButtonFormField<int>(
                                    isExpanded: true,
                                    value: _accessToResources,
                                    decoration: _buildInputDecoration(
                                      label: 'Access to Educational Resources',
                                      icon: Icons.menu_book_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('Low (Limited Access)', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 1, child: Text('Medium (Standard Access)', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 2, child: Text('High (Comprehensive)', overflow: TextOverflow.ellipsis)),
                                    ],
                                    onChanged: (val) => setState(() => _accessToResources = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Family / Parental Income Bracket Dropdown
                                  DropdownButtonFormField<int>(
                                    isExpanded: true,
                                    value: _familyIncome,
                                    decoration: _buildInputDecoration(
                                      label: 'Family Income Bracket',
                                      icon: Icons.account_balance_wallet_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('Low Income', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 1, child: Text('Medium Income', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 2, child: Text('High Income', overflow: TextOverflow.ellipsis)),
                                    ],
                                    onChanged: (val) => setState(() => _familyIncome = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Parental Involvement Dropdown
                                  DropdownButtonFormField<int>(
                                    isExpanded: true,
                                    value: _parentalInvolvement,
                                    decoration: _buildInputDecoration(
                                      label: 'Parental Involvement Level',
                                      icon: Icons.family_restroom_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('Low Involvement', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 1, child: Text('Medium Involvement', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 2, child: Text('High Involvement', overflow: TextOverflow.ellipsis)),
                                    ],
                                    onChanged: (val) => setState(() => _parentalInvolvement = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Parental Education Level Dropdown
                                  DropdownButtonFormField<int>(
                                    isExpanded: true,
                                    value: _parentalEducationLevel,
                                    decoration: _buildInputDecoration(
                                      label: 'Parental Education Level',
                                      icon: Icons.school_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('High School', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 1, child: Text('College / Graduate', overflow: TextOverflow.ellipsis)),
                                      DropdownMenuItem(value: 2, child: Text('Postgraduate / Master+', overflow: TextOverflow.ellipsis)),
                                    ],
                                    onChanged: (val) => setState(() => _parentalEducationLevel = val!),
                                  ),
                                  const SizedBox(height: 12),

                                  // Learning Disabilities Dropdown
                                  DropdownButtonFormField<int>(
                                    isExpanded: true,
                                    value: _learningDisabilities,
                                    decoration: _buildInputDecoration(
                                      label: 'Learning Disability Status',
                                      icon: Icons.accessibility_new_outlined,
                                    ),
                                    items: const [
                                      DropdownMenuItem(value: 0, child: Text('No')),
                                      DropdownMenuItem(value: 1, child: Text('Yes')),
                                    ],
                                    onChanged: (val) => setState(() => _learningDisabilities = val!),
                                  ),
                                  const SizedBox(height: 20),

                                  // Submit Save Habits Button
                                  if (_isSaving)
                                    const Center(child: CircularProgressIndicator())
                                  else
                                    SizedBox(
                                      width: double.infinity,
                                      height: 50,
                                      child: ElevatedButton(
                                        style: ElevatedButton.styleFrom(
                                          backgroundColor: const Color(0xFF154486),
                                          foregroundColor: Colors.white,
                                          elevation: 4,
                                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
                                        ),
                                        onPressed: _saveStudentHabits,
                                        child: Row(
                                          mainAxisAlignment: MainAxisAlignment.center,
                                          children: [
                                            const Icon(Icons.save_outlined, size: 20),
                                            const SizedBox(width: 8),
                                            Flexible(
                                              child: FittedBox(
                                                fit: BoxFit.scaleDown,
                                                child: Text(
                                                  'SAVE HABITS FOR $_selectedSubject',
                                                  maxLines: 1,
                                                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14, letterSpacing: 0.6),
                                                ),
                                              ),
                                            ),
                                          ],
                                        ),
                                      ),
                                    ),
                                ],
                              ),
                            ),
                          ),
                        ),

                        const SizedBox(height: 16),

                        // AI Recommendations Container Card
                        if (recommendations.isNotEmpty) ...[
                          Card(
                            elevation: 8,
                            shadowColor: Colors.black26,
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24)),
                            color: Colors.white,
                            child: Padding(
                              padding: const EdgeInsets.all(22.0),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      const Icon(Icons.stars_rounded, color: Color(0xFF154486), size: 24),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: Text(
                                          '$_selectedSubject Recommendations',
                                          style: const TextStyle(
                                            fontSize: 16,
                                            fontWeight: FontWeight.bold,
                                            color: Color(0xFF154486),
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 14),
                                  ...() {
                                    final valid = recommendations.where((r) {
                                      final t = r.trim();
                                      if (t.isEmpty) return false;
                                      final lower = t.toLowerCase();
                                      if (lower.startsWith('module') ||
                                          lower.startsWith('chapter') ||
                                          lower.startsWith('curated') ||
                                          lower.startsWith('department of') ||
                                          lower.startsWith('faculty of')) {
                                        return false;
                                      }
                                      if (t.endsWith(':')) return false;
                                      if (t.toUpperCase() == t && t.length < 120) return false;
                                      return true;
                                    }).toList();
                                    final listToDisplay = valid.isNotEmpty
                                        ? valid
                                        : [
                                            'Establish a structured weekly revision schedule focusing on core conceptual foundations and problem solving.',
                                            'Review prerequisite module concepts and participate in dedicated faculty tutoring or peer study sessions.',
                                            'Engage with hands-on practice problems and departmental question banks to reinforce practical proficiency.',
                                          ];
                                    return listToDisplay.map(
                                    (rec) {
                                      final cleanRec = rec
                                          .replaceAll('🎓 UNIVERSITY GUIDELINE:', '')
                                          .replaceAll('🎓', '')
                                          .replaceAll('DSA FOCUS:', '')
                                          .replaceAll('AI FOCUS:', '')
                                          .replaceAll('CLOUD FOCUS:', '')
                                          .trim();
                                      return Container(
                                        margin: const EdgeInsets.only(bottom: 10),
                                        padding: const EdgeInsets.all(14),
                                        decoration: BoxDecoration(
                                          color: const Color(0xFF1E3C72).withOpacity(0.06),
                                          borderRadius: BorderRadius.circular(14),
                                          border: Border.all(color: const Color(0xFF1E3C72).withOpacity(0.15)),
                                        ),
                                        child: Row(
                                          crossAxisAlignment: CrossAxisAlignment.start,
                                          children: [
                                            const Icon(Icons.check_circle_outline, color: Color(0xFF154486), size: 18),
                                            const SizedBox(width: 10),
                                            Expanded(
                                              child: Text(
                                                cleanRec.isEmpty ? rec : cleanRec,
                                                style: const TextStyle(
                                                  fontSize: 13,
                                                  height: 1.4,
                                                  color: Color(0xFF0F2B5B),
                                                  fontWeight: FontWeight.w600,
                                                ),
                                              ),
                                            ),
                                          ],
                                        ),
                                      );
                                    },
                                  ).toList();
                                }(),
                                  const SizedBox(height: 6),
                                  SizedBox(
                                    width: double.infinity,
                                    height: 46,
                                    child: OutlinedButton.icon(
                                      style: OutlinedButton.styleFrom(
                                        foregroundColor: const Color(0xFF154486),
                                        side: const BorderSide(color: Color(0xFF154486), width: 1.5),
                                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                                      ),
                                      icon: const Icon(Icons.chat_bubble_outline, size: 18),
                                      label: const Text(
                                        'Chat with AI Mentor About Recommendations',
                                        style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                                      ),
                                      onPressed: () {
                                        final chatStudentData = <String, dynamic>{
                                          'Hours_Studied': _hoursStudied,
                                          'Sleep_Hours': _sleepHours,
                                          'Motivation_Level': _motivationLevel,
                                          'Teacher_Quality': _teacherQuality,
                                          'Internet_Access': _internetAccess,
                                          'Extracurricular_Activities': _extracurriculars,
                                          'Physical_Activity': _physicalActivity,
                                          'Age': _age,
                                          'Access_to_Resources': _accessToResources,
                                          'Family_Income': _familyIncome,
                                          'Parental_Involvement': _parentalInvolvement,
                                          'Learning_Disabilities': _learningDisabilities,
                                          'Parental_Education_Level': _parentalEducationLevel,
                                          if (selectedPred?['attendance'] != null)
                                            'Attendance': selectedPred!['attendance'],
                                          if (selectedPred?['previousScore'] != null)
                                            'Previous_Scores_Semester_Wise': selectedPred!['previousScore'],
                                        };
                                        Navigator.of(context).push(
                                          MaterialPageRoute(
                                            builder: (_) => RecommendationChatScreen(
                                              subject: _selectedSubject,
                                              predictedScore: scoreNum?.toDouble() ?? 0.0,
                                              recommendations: recommendations,
                                              studentData: chatStudentData,
                                            ),
                                          ),
                                        );
                                      },
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                          const SizedBox(height: 16),
                        ],

                        // Quote Footer
                        Center(
                          child: Text(
                            '"Education is the most powerful weapon to change the future."',
                            style: TextStyle(fontSize: 11, fontStyle: FontStyle.italic, color: Colors.white.withOpacity(0.85)),
                          ),
                        ),
                        const SizedBox(height: 10),
                      ],
                    ),
                  ),
                );
              },
            ),
    );
  }

  InputDecoration _buildInputDecoration({
    required String label,
    required IconData icon,
  }) {
    return InputDecoration(
      labelText: label,
      labelStyle: TextStyle(color: Colors.grey.shade600, fontSize: 13),
      prefixIcon: Icon(icon, color: const Color(0xFF154486), size: 20),
      filled: true,
      fillColor: const Color(0xFFF4F7FB),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Color(0xFFBDD3F5)),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Color(0xFFBDD3F5)),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Color(0xFF1D61E7), width: 2),
      ),
    );
  }

  Widget _buildDashboardQuizAlertCard(Map<String, dynamic> alert) {
    final subject = (alert['subject'] ?? '').toString();
    final status = (alert['status'] ?? '').toString();
    final category = (alert['category'] ?? '').toString();
    final prevScore = alert['previous_score'];
    final total = alert['total_questions'] ?? 10;
    final message = (alert['message'] ?? '').toString();
    final comparison = alert['comparison'] as Map<String, dynamic>?;

    final Color catColor = category.toLowerCase() == 'poor'
        ? const Color(0xFFC62828)
        : category.toLowerCase() == 'good'
            ? const Color(0xFFEF6C00)
            : category.toLowerCase() == 'excellent'
                ? const Color(0xFF2E7D32)
                : Colors.blueGrey.shade700;

    final IconData catIcon = category.toLowerCase() == 'poor'
        ? Icons.warning_amber_rounded
        : category.toLowerCase() == 'good'
            ? Icons.thumb_up_alt_rounded
            : category.toLowerCase() == 'excellent'
                ? Icons.emoji_events_rounded
                : Icons.event_busy_rounded;

    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      elevation: 5,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
      color: Colors.white,
      child: Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(18),
          border: Border(left: BorderSide(color: catColor, width: 5)),
        ),
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(catIcon, color: catColor, size: 20),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Last Week Quiz: $subject',
                    style: const TextStyle(
                      fontSize: 13.5,
                      fontWeight: FontWeight.bold,
                      color: Color(0xFF154486),
                    ),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
                  decoration: BoxDecoration(
                    color: catColor.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text(
                    status == 'completed' && prevScore != null ? '$prevScore/$total • $category' : category,
                    style: TextStyle(color: catColor, fontWeight: FontWeight.bold, fontSize: 11.5),
                  ),
                ),
              ],
            ),
            if (message.isNotEmpty) ...[
              const SizedBox(height: 6),
              Text(
                message,
                style: const TextStyle(fontSize: 12.5, height: 1.35, color: Color(0xFF102A43)),
              ),
            ],
            if (comparison != null && comparison['summary'] != null) ...[
              const SizedBox(height: 4),
              Text(
                comparison['summary'].toString(),
                style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: catColor),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildWeeklyQuizBanner() {
    final subjectCards = (_quizOverview?['subjects'] as List<dynamic>? ?? []).cast<Map<String, dynamic>>();
    final currentCard = subjectCards.where((c) => c['subject'] == _selectedSubject).firstOrNull;
    final weekId = (_quizOverview?['current_week']?['week_id'] ?? 'This Week').toString();
    final attempted = currentCard?['attempted'] == true;
    final score = currentCard?['score'];
    final cat = (currentCard?['category'] ?? '').toString();

    return Card(
      elevation: 6,
      shadowColor: Colors.black26,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
      color: Colors.white,
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.quiz_rounded, color: Color(0xFF154486), size: 24),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Weekly Subject Quiz',
                        style: TextStyle(fontSize: 15.5, fontWeight: FontWeight.bold, color: Color(0xFF154486)),
                      ),
                      Text(
                        attempted
                            ? '$_selectedSubject ($weekId): Completed • $score/10 ($cat)'
                            : '$_selectedSubject ($weekId): 10 MCQs ready',
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                          color: attempted ? Colors.green.shade700 : Colors.grey.shade700,
                        ),
                      ),
                    ],
                  ),
                ),
                if (_isLoadingQuizzes)
                  const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: ElevatedButton.icon(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFF154486),
                      foregroundColor: Colors.white,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      padding: const EdgeInsets.symmetric(vertical: 11),
                    ),
                    icon: Icon(attempted ? Icons.visibility_outlined : Icons.play_arrow_rounded, size: 18),
                    label: Text(
                      attempted ? 'View Quiz Result' : 'Start Weekly Quiz',
                      style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.bold),
                    ),
                    onPressed: () async {
                      await Navigator.of(context).push(
                        MaterialPageRoute(
                          builder: (_) => QuizAttemptScreen(subject: _selectedSubject),
                        ),
                      );
                      _loadQuizSummary();
                    },
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      foregroundColor: const Color(0xFF154486),
                      side: const BorderSide(color: Color(0xFF154486)),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      padding: const EdgeInsets.symmetric(vertical: 11),
                    ),
                    icon: const Icon(Icons.dashboard_customize_outlined, size: 17),
                    label: const Text(
                      'All Quizzes',
                      style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.bold),
                    ),
                    onPressed: () async {
                      await Navigator.of(context).push(
                        MaterialPageRoute(builder: (_) => const QuizHubScreen()),
                      );
                      _loadQuizSummary();
                    },
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildHeaderChip(IconData icon, String label) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: Colors.white.withOpacity(0.9),
        borderRadius: BorderRadius.circular(12),
        boxShadow: const [
          BoxShadow(color: Colors.black12, blurRadius: 4, offset: Offset(0, 2)),
        ],
      ),
      child: FittedBox(
        fit: BoxFit.scaleDown,
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 12, color: const Color(0xFF154486)),
            const SizedBox(width: 4),
            Text(
              label,
              style: const TextStyle(
                color: Color(0xFF154486),
                fontSize: 10,
                fontWeight: FontWeight.bold,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
