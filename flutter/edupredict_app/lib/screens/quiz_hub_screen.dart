import 'package:flutter/material.dart';
import '../services/quiz_service.dart';
import 'quiz_attempt_screen.dart';
import 'quiz_history_screen.dart';

class QuizHubScreen extends StatefulWidget {
  const QuizHubScreen({super.key});

  @override
  State<QuizHubScreen> createState() => _QuizHubScreenState();
}

class _QuizHubScreenState extends State<QuizHubScreen> {
  bool _isLoading = true;
  String? _errorMessage;

  Map<String, dynamic> _currentWeek = {};
  List<Map<String, dynamic>> _subjects = [];
  List<Map<String, dynamic>> _previousAlerts = [];

  @override
  void initState() {
    super.initState();
    _loadOverview();
  }

  Future<void> _loadOverview() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });
    try {
      final res = await QuizService.fetchSubjectsOverview();
      if (!mounted) return;
      setState(() {
        _currentWeek = (res['current_week'] as Map<String, dynamic>?) ?? {};
        _subjects = (res['subjects'] as List<dynamic>? ?? []).cast<Map<String, dynamic>>();
        _previousAlerts = (res['previous_week_alerts'] as List<dynamic>? ?? []).cast<Map<String, dynamic>>();
        _isLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMessage = e.toString().replaceFirst('Exception: ', '');
        _isLoading = false;
      });
    }
  }

  Color _catColor(String category) {
    switch (category.toLowerCase()) {
      case 'poor':
        return const Color(0xFFC62828);
      case 'good':
        return const Color(0xFFEF6C00);
      case 'excellent':
        return const Color(0xFF2E7D32);
      case 'missed':
        return Colors.blueGrey.shade700;
      default:
        return const Color(0xFF154486);
    }
  }

  IconData _catIcon(String category) {
    switch (category.toLowerCase()) {
      case 'poor':
        return Icons.warning_amber_rounded;
      case 'good':
        return Icons.thumb_up_alt_rounded;
      case 'excellent':
        return Icons.emoji_events_rounded;
      case 'missed':
        return Icons.event_busy_rounded;
      default:
        return Icons.quiz_outlined;
    }
  }

  @override
  Widget build(BuildContext context) {
    final weekId = (_currentWeek['week_id'] ?? '').toString();
    final weekStart = (_currentWeek['week_start'] ?? '').toString();
    final weekEnd = (_currentWeek['week_end'] ?? '').toString();

    return Scaffold(
      backgroundColor: const Color(0xFF15366D),
      appBar: AppBar(
        title: const Text('Weekly Subject Quizzes', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18)),
        backgroundColor: const Color(0xFF15366D),
        foregroundColor: Colors.white,
        elevation: 0,
        actions: [
          IconButton(
            icon: const Icon(Icons.history),
            tooltip: 'Quiz History & Progress',
            onPressed: () {
              Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => const QuizHistoryScreen()),
              );
            },
          ),
        ],
      ),
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            colors: [Color(0xFF15366D), Color(0xFF1E468A), Color(0xFF2B62B8)],
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
          ),
        ),
        child: _isLoading
            ? const Center(child: CircularProgressIndicator(color: Colors.white))
            : _errorMessage != null
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Card(
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
                        child: Padding(
                          padding: const EdgeInsets.all(22),
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              const Icon(Icons.cloud_off, color: Colors.red, size: 42),
                              const SizedBox(height: 12),
                              Text(_errorMessage!, textAlign: TextAlign.center),
                              const SizedBox(height: 16),
                              ElevatedButton.icon(
                                onPressed: _loadOverview,
                                icon: const Icon(Icons.refresh),
                                label: const Text('Retry'),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  )
                : RefreshIndicator(
                    onRefresh: _loadOverview,
                    child: ListView(
                      padding: const EdgeInsets.all(16),
                      children: [
                        // Current Week Period Header Card
                        Container(
                          padding: const EdgeInsets.all(16),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.14),
                            borderRadius: BorderRadius.circular(18),
                            border: Border.all(color: Colors.white.withValues(alpha: 0.25)),
                          ),
                          child: Row(
                            children: [
                              const Icon(Icons.calendar_month_rounded, color: Colors.amber, size: 28),
                              const SizedBox(width: 12),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      'Active Weekly Cycle • $weekId',
                                      style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 15,
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                    const SizedBox(height: 2),
                                    Text(
                                      'Monday $weekStart to Sunday $weekEnd • 10 MCQs per subject',
                                      style: const TextStyle(color: Colors.white70, fontSize: 12),
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(height: 16),

                        // Previous Week Performance Alerts (Only shown when alerts exist!)
                        if (_previousAlerts.isNotEmpty) ...[
                          const Padding(
                            padding: EdgeInsets.only(left: 4, bottom: 8),
                            child: Row(
                              children: [
                                Icon(Icons.notifications_active_outlined, color: Colors.amber, size: 19),
                                SizedBox(width: 6),
                                Text(
                                  'Previous Week Performance Alerts',
                                  style: TextStyle(
                                    color: Colors.white,
                                    fontSize: 15.5,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          ..._previousAlerts.map(_buildPreviousAlertCard),
                          const SizedBox(height: 10),
                        ],

                        // Subject-Wise Weekly Quiz Cards
                        const Padding(
                          padding: EdgeInsets.only(left: 4, bottom: 8),
                          child: Text(
                            'This Week\'s Subject Quizzes',
                            style: TextStyle(
                              color: Colors.white,
                              fontSize: 15.5,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ),
                        ..._subjects.map(_buildSubjectQuizCard),

                        const SizedBox(height: 10),
                        SizedBox(
                          width: double.infinity,
                          height: 48,
                          child: OutlinedButton.icon(
                            style: OutlinedButton.styleFrom(
                              foregroundColor: Colors.white,
                              side: const BorderSide(color: Colors.white70),
                              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                            ),
                            icon: const Icon(Icons.bar_chart_rounded),
                            label: const Text(
                              'View Full Quiz History & Progress Chart',
                              style: TextStyle(fontWeight: FontWeight.bold),
                            ),
                            onPressed: () {
                              Navigator.of(context).push(
                                MaterialPageRoute(builder: (_) => const QuizHistoryScreen()),
                              );
                            },
                          ),
                        ),
                        const SizedBox(height: 16),
                      ],
                    ),
                  ),
      ),
    );
  }

  Widget _buildPreviousAlertCard(Map<String, dynamic> alert) {
    final subject = (alert['subject'] ?? '').toString();
    final status = (alert['status'] ?? '').toString();
    final category = (alert['category'] ?? '').toString();
    final prevScore = alert['previous_score'];
    final totalQ = alert['total_questions'] ?? 10;
    final message = (alert['message'] ?? '').toString();
    final comparison = alert['comparison'] as Map<String, dynamic>?;
    final color = _catColor(category);

    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
      color: Colors.white,
      child: Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(18),
          border: Border(left: BorderSide(color: color, width: 5)),
        ),
        padding: const EdgeInsets.all(15),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(_catIcon(category), color: color, size: 22),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Subject: $subject',
                    style: const TextStyle(
                      fontSize: 14.5,
                      fontWeight: FontWeight.bold,
                      color: Color(0xFF154486),
                    ),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text(
                    category,
                    style: TextStyle(color: color, fontWeight: FontWeight.bold, fontSize: 12),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            if (status == 'completed' && prevScore != null)
              Text(
                'Previous week\'s score: $prevScore/$totalQ',
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: color),
              ),
            if (message.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(
                message,
                style: const TextStyle(fontSize: 12.8, height: 1.4, color: Color(0xFF102A43)),
              ),
            ],
            if (comparison != null && comparison['summary'] != null) ...[
              const SizedBox(height: 6),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                decoration: BoxDecoration(
                  color: const Color(0xFFF3F6FC),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Row(
                  children: [
                    Icon(Icons.trending_up, size: 15, color: color),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        comparison['summary'].toString(),
                        style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: Colors.grey.shade800),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildSubjectQuizCard(Map<String, dynamic> cardData) {
    final subject = (cardData['subject'] ?? '').toString();
    final attempted = cardData['attempted'] == true;
    final score = cardData['score'];
    final total = cardData['total_questions'] ?? 10;
    final category = (cardData['category'] ?? '').toString();
    final catColor = attempted ? _catColor(category) : const Color(0xFF154486);

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      elevation: 6,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
      color: Colors.white,
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                CircleAvatar(
                  backgroundColor: catColor.withValues(alpha: 0.12),
                  child: Icon(
                    attempted ? _catIcon(category) : Icons.quiz_outlined,
                    color: catColor,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        subject,
                        style: const TextStyle(
                          fontSize: 15.5,
                          fontWeight: FontWeight.bold,
                          color: Color(0xFF154486),
                        ),
                      ),
                      const SizedBox(height: 3),
                      Text(
                        attempted
                            ? 'Completed • Score: $score/$total ($category)'
                            : 'Available • $total Questions • Weekly Quiz',
                        style: TextStyle(
                          fontSize: 12.5,
                          fontWeight: FontWeight.w600,
                          color: attempted ? catColor : Colors.green.shade700,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            SizedBox(
              width: double.infinity,
              height: 44,
              child: ElevatedButton.icon(
                style: ElevatedButton.styleFrom(
                  backgroundColor: attempted ? Colors.grey.shade100 : const Color(0xFF154486),
                  foregroundColor: attempted ? const Color(0xFF154486) : Colors.white,
                  elevation: attempted ? 0 : 2,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                ),
                icon: Icon(attempted ? Icons.visibility_outlined : Icons.play_arrow_rounded),
                label: Text(
                  attempted ? 'View Submitted Result' : 'Start Quiz',
                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13.5),
                ),
                onPressed: () async {
                  await Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => QuizAttemptScreen(subject: subject),
                    ),
                  );
                  _loadOverview();
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
