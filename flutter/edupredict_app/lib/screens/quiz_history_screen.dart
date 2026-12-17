import 'package:flutter/material.dart';
import '../services/quiz_service.dart';
import 'quiz_result_screen.dart';

class QuizHistoryScreen extends StatefulWidget {
  final String? initialSubject;

  const QuizHistoryScreen({super.key, this.initialSubject});

  @override
  State<QuizHistoryScreen> createState() => _QuizHistoryScreenState();
}

class _QuizHistoryScreenState extends State<QuizHistoryScreen> {
  bool _isLoading = true;
  String? _errorMessage;
  String? _selectedSubject; // null = All

  final List<String> _subjects = const [
    'Data Structures & Algorithms',
    'Artificial Intelligence',
    'Cloud Computing',
  ];

  List<Map<String, dynamic>> _history = [];
  Map<String, dynamic> _categoryCounts = const {'Poor': 0, 'Good': 0, 'Excellent': 0};
  double _averageScore = 0.0;
  double _averagePercentage = 0.0;

  @override
  void initState() {
    super.initState();
    _selectedSubject = widget.initialSubject;
    _loadHistory();
  }

  Future<void> _loadHistory() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });
    try {
      final res = await QuizService.fetchHistory(subjectId: _selectedSubject);
      if (!mounted) return;
      final rows = (res['history'] as List<dynamic>? ?? []).cast<Map<String, dynamic>>();
      setState(() {
        _history = rows;
        _categoryCounts = (res['category_counts'] as Map<String, dynamic>?) ?? {'Poor': 0, 'Good': 0, 'Excellent': 0};
        _averageScore = (res['average_score'] as num?)?.toDouble() ?? 0.0;
        _averagePercentage = (res['average_percentage'] as num?)?.toDouble() ?? 0.0;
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

  Color _catColor(String cat) {
    switch (cat.toLowerCase()) {
      case 'poor':
        return const Color(0xFFC62828);
      case 'good':
        return const Color(0xFFEF6C00);
      case 'excellent':
        return const Color(0xFF2E7D32);
      default:
        return const Color(0xFF154486);
    }
  }

  @override
  Widget build(BuildContext context) {
    // Chronological order (oldest -> newest) for the progress chart
    final chartAttempts = _history.reversed.toList();

    return Scaffold(
      backgroundColor: const Color(0xFF15366D),
      appBar: AppBar(
        title: const Text('Quiz History & Progress', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18)),
        backgroundColor: const Color(0xFF15366D),
        foregroundColor: Colors.white,
        elevation: 0,
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _loadHistory,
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
        child: Column(
          children: [
            // Subject Filter Chips
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Row(
                children: [
                  _buildFilterChip('All Subjects', null),
                  ..._subjects.map((s) {
                    final short = s.contains('Data') ? 'DSA' : s.contains('Artificial') ? 'AI' : 'Cloud';
                    return _buildFilterChip(short, s);
                  }),
                ],
              ),
            ),

            Expanded(
              child: _isLoading
                  ? const Center(child: CircularProgressIndicator(color: Colors.white))
                  : _errorMessage != null
                      ? Center(
                          child: Padding(
                            padding: const EdgeInsets.all(20),
                            child: Card(
                              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
                              child: Padding(
                                padding: const EdgeInsets.all(20),
                                child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    const Icon(Icons.error_outline, color: Colors.red, size: 38),
                                    const SizedBox(height: 10),
                                    Text(_errorMessage!, textAlign: TextAlign.center),
                                    const SizedBox(height: 12),
                                    ElevatedButton(onPressed: _loadHistory, child: const Text('Retry')),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        )
                      : _history.isEmpty
                          ? Center(
                              child: Padding(
                                padding: const EdgeInsets.all(24),
                                child: Card(
                                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
                                  child: Padding(
                                    padding: const EdgeInsets.all(24),
                                    child: Column(
                                      mainAxisSize: MainAxisSize.min,
                                      children: const [
                                        Icon(Icons.history_edu_outlined, color: Color(0xFF154486), size: 48),
                                        SizedBox(height: 12),
                                        Text(
                                          'No Quiz History Yet',
                                          style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold, color: Color(0xFF154486)),
                                        ),
                                        SizedBox(height: 6),
                                        Text(
                                          'Complete your first weekly quiz to track weekly scores, categories, and improvement trends over time.',
                                          textAlign: TextAlign.center,
                                          style: TextStyle(fontSize: 13, color: Colors.black54),
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                              ),
                            )
                          : RefreshIndicator(
                              onRefresh: _loadHistory,
                              child: ListView(
                                padding: const EdgeInsets.all(16),
                                children: [
                                  // Progress Chart & Summary Card
                                  Card(
                                    elevation: 8,
                                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
                                    color: Colors.white,
                                    child: Padding(
                                      padding: const EdgeInsets.all(18),
                                      child: Column(
                                        crossAxisAlignment: CrossAxisAlignment.start,
                                        children: [
                                          Row(
                                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                            children: [
                                              const Text(
                                                'Progress Overview',
                                                style: TextStyle(
                                                  fontSize: 16,
                                                  fontWeight: FontWeight.bold,
                                                  color: Color(0xFF154486),
                                                ),
                                              ),
                                              Text(
                                                'Avg: ${_averageScore.toStringAsFixed(1)}/10 (${_averagePercentage.toStringAsFixed(1)}%)',
                                                style: const TextStyle(
                                                  fontSize: 13,
                                                  fontWeight: FontWeight.bold,
                                                  color: Color(0xFF1D61E7),
                                                ),
                                              ),
                                            ],
                                          ),
                                          const SizedBox(height: 12),
                                          Row(
                                            children: [
                                              _buildCountPill('Excellent', (_categoryCounts['Excellent'] as num?)?.toInt() ?? 0, const Color(0xFF2E7D32)),
                                              const SizedBox(width: 8),
                                              _buildCountPill('Good', (_categoryCounts['Good'] as num?)?.toInt() ?? 0, const Color(0xFFEF6C00)),
                                              const SizedBox(width: 8),
                                              _buildCountPill('Poor', (_categoryCounts['Poor'] as num?)?.toInt() ?? 0, const Color(0xFFC62828)),
                                            ],
                                          ),
                                          const SizedBox(height: 16),
                                          SizedBox(
                                            height: 150,
                                            width: double.infinity,
                                            child: CustomPaint(
                                              painter: _ProgressChartPainter(chartAttempts),
                                            ),
                                          ),
                                          const SizedBox(height: 6),
                                          Center(
                                            child: Text(
                                              'Score Trajectory Across ${chartAttempts.length} Attempt(s) (0 – 10)',
                                              style: TextStyle(fontSize: 11, color: Colors.grey.shade600),
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                  ),
                                  const SizedBox(height: 14),

                                  const Padding(
                                    padding: EdgeInsets.only(left: 4, bottom: 8),
                                    child: Text(
                                      'Attempt Log (Tap to Review)',
                                      style: TextStyle(
                                        color: Colors.white,
                                        fontSize: 15,
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                  ),

                                  ..._history.map((attempt) {
                                    final subj = (attempt['subject'] ?? '').toString();
                                    final weekId = (attempt['week_id'] ?? '').toString();
                                    final score = (attempt['score'] as num?)?.toInt() ?? 0;
                                    final total = (attempt['total_questions'] as num?)?.toInt() ?? 10;
                                    final pct = (attempt['percentage'] as num?)?.toDouble() ?? 0.0;
                                    final cat = (attempt['category'] ?? 'Good').toString();
                                    final attemptDate = (attempt['attempt_date'] ?? '').toString();
                                    final color = _catColor(cat);

                                    return Card(
                                      margin: const EdgeInsets.only(bottom: 10),
                                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
                                      color: Colors.white,
                                      child: ListTile(
                                        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                                        onTap: () {
                                          Navigator.of(context).push(
                                            MaterialPageRoute(
                                              builder: (_) => QuizResultScreen(result: attempt),
                                            ),
                                          );
                                        },
                                        leading: CircleAvatar(
                                          radius: 24,
                                          backgroundColor: color.withValues(alpha: 0.12),
                                          child: Text(
                                            '$score/$total',
                                            style: TextStyle(
                                              color: color,
                                              fontWeight: FontWeight.w800,
                                              fontSize: 13,
                                            ),
                                          ),
                                        ),
                                        title: Text(
                                          subj,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(
                                            fontWeight: FontWeight.bold,
                                            color: Color(0xFF154486),
                                            fontSize: 14.5,
                                          ),
                                        ),
                                        subtitle: Text(
                                          'Week $weekId • $attemptDate • ${pct.toStringAsFixed(0)}%',
                                          style: TextStyle(fontSize: 12, color: Colors.grey.shade700),
                                        ),
                                        trailing: Container(
                                          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                                          decoration: BoxDecoration(
                                            color: color.withValues(alpha: 0.12),
                                            borderRadius: BorderRadius.circular(14),
                                          ),
                                          child: Text(
                                            cat,
                                            style: TextStyle(
                                              color: color,
                                              fontWeight: FontWeight.bold,
                                              fontSize: 12,
                                            ),
                                          ),
                                        ),
                                      ),
                                    );
                                  }),
                                ],
                              ),
                            ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildFilterChip(String label, String? subjectValue) {
    final isSelected = _selectedSubject == subjectValue;
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: ChoiceChip(
        label: Text(
          label,
          style: TextStyle(
            color: isSelected ? const Color(0xFF15366D) : Colors.white,
            fontWeight: FontWeight.bold,
            fontSize: 12.5,
          ),
        ),
        selected: isSelected,
        selectedColor: Colors.amber,
        backgroundColor: Colors.white.withValues(alpha: 0.18),
        side: BorderSide.none,
        onSelected: (_) {
          setState(() => _selectedSubject = subjectValue);
          _loadHistory();
        },
      ),
    );
  }

  Widget _buildCountPill(String label, int count, Color color) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 6),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.1),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Column(
          children: [
            Text(
              '$count',
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold, color: color),
            ),
            Text(
              label,
              style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: color),
            ),
          ],
        ),
      ),
    );
  }
}

class _ProgressChartPainter extends CustomPainter {
  final List<Map<String, dynamic>> attempts;

  _ProgressChartPainter(this.attempts);

  @override
  void paint(Canvas canvas, Size size) {
    if (attempts.isEmpty) return;

    const double leftPad = 28;
    const double rightPad = 14;
    const double topPad = 12;
    const double bottomPad = 24;

    final chartW = size.width - leftPad - rightPad;
    final chartH = size.height - topPad - bottomPad;

    final gridPaint = Paint()
      ..color = Colors.grey.shade300
      ..strokeWidth = 1;

    final textPainter = TextPainter(textDirection: TextDirection.ltr);

    // Draw horizontal score guidelines at 0, 4, 7, 10
    for (final mark in [0, 4, 7, 10]) {
      final y = topPad + chartH - (mark / 10.0) * chartH;
      canvas.drawLine(Offset(leftPad, y), Offset(size.width - rightPad, y), gridPaint);
      textPainter.text = TextSpan(
        text: '$mark',
        style: TextStyle(fontSize: 10, color: Colors.grey.shade600),
      );
      textPainter.layout();
      textPainter.paint(canvas, Offset(4, y - 6));
    }

    final points = <Offset>[];
    final colors = <Color>[];
    final count = attempts.length;

    for (int i = 0; i < count; i++) {
      final score = (attempts[i]['score'] as num?)?.toDouble() ?? 0.0;
      final cat = (attempts[i]['category'] ?? '').toString().toLowerCase();
      final x = count == 1 ? leftPad + chartW / 2 : leftPad + (i / (count - 1)) * chartW;
      final y = topPad + chartH - (score.clamp(0, 10) / 10.0) * chartH;
      points.add(Offset(x, y));

      if (cat == 'poor') {
        colors.add(const Color(0xFFC62828));
      } else if (cat == 'good') {
        colors.add(const Color(0xFFEF6C00));
      } else {
        colors.add(const Color(0xFF2E7D32));
      }

      // Draw week label at bottom
      final weekLabel = (attempts[i]['week_id'] ?? '').toString().split('-').last;
      textPainter.text = TextSpan(
        text: weekLabel,
        style: TextStyle(fontSize: 9.5, color: Colors.grey.shade700),
      );
      textPainter.layout();
      textPainter.paint(canvas, Offset(x - textPainter.width / 2, size.height - 16));
    }

    if (points.length > 1) {
      final linePaint = Paint()
        ..color = const Color(0xFF154486)
        ..strokeWidth = 2.5
        ..style = PaintingStyle.stroke;

      final path = Path()..moveTo(points.first.dx, points.first.dy);
      for (int i = 1; i < points.length; i++) {
        path.lineTo(points[i].dx, points[i].dy);
      }
      canvas.drawPath(path, linePaint);
    }

    for (int i = 0; i < points.length; i++) {
      canvas.drawCircle(points[i], 6, Paint()..color = colors[i]);
      canvas.drawCircle(points[i], 3, Paint()..color = Colors.white);
    }
  }

  @override
  bool shouldRepaint(covariant _ProgressChartPainter oldDelegate) => oldDelegate.attempts != attempts;
}
