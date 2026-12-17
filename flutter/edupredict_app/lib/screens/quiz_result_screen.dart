import 'package:flutter/material.dart';

class QuizResultScreen extends StatelessWidget {
  final Map<String, dynamic> result;

  const QuizResultScreen({
    super.key,
    required this.result,
  });

  Color _categoryColor(String category) {
    switch (category.toLowerCase()) {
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

  Color _categoryBg(String category) {
    switch (category.toLowerCase()) {
      case 'poor':
        return Colors.red.shade50;
      case 'good':
        return Colors.orange.shade50;
      case 'excellent':
        return Colors.green.shade50;
      default:
        return Colors.blue.shade50;
    }
  }

  IconData _categoryIcon(String category) {
    switch (category.toLowerCase()) {
      case 'poor':
        return Icons.warning_amber_rounded;
      case 'good':
        return Icons.thumb_up_alt_rounded;
      case 'excellent':
        return Icons.emoji_events_rounded;
      default:
        return Icons.assignment_turned_in_rounded;
    }
  }

  @override
  Widget build(BuildContext context) {
    final subject = (result['subject'] ?? 'Subject').toString();
    final weekId = (result['week_id'] ?? '').toString();
    final score = (result['score'] as num?)?.toInt() ?? 0;
    final total = (result['total_questions'] as num?)?.toInt() ?? 10;
    final correctCount = (result['correct_count'] as num?)?.toInt() ?? score;
    final incorrectCount = (result['incorrect_count'] as num?)?.toInt() ?? (total - score);
    final percentage = (result['percentage'] as num?)?.toDouble() ?? (total > 0 ? (score / total) * 100 : 0.0);
    final category = (result['category'] ?? 'Good').toString();
    final explanation = (result['explanation'] ?? '').toString();
    final recommendation = (result['recommendation_message'] ?? '').toString();
    final weakTopics = (result['weak_topics'] as List<dynamic>?)?.map((e) => e.toString()).toList() ?? [];
    final questionResults = (result['question_results'] as List<dynamic>?)?.cast<Map<String, dynamic>>() ?? [];

    final catColor = _categoryColor(category);
    final catBg = _categoryBg(category);

    return Scaffold(
      backgroundColor: const Color(0xFF15366D),
      appBar: AppBar(
        title: const Text('Quiz Result', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18)),
        backgroundColor: const Color(0xFF15366D),
        foregroundColor: Colors.white,
        elevation: 0,
      ),
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            colors: [Color(0xFF15366D), Color(0xFF1E468A), Color(0xFF2B62B8)],
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
          ),
        ),
        child: SingleChildScrollView(
          physics: const BouncingScrollPhysics(),
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Score & Category Summary Card
              Card(
                elevation: 8,
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24)),
                color: Colors.white,
                child: Padding(
                  padding: const EdgeInsets.all(22),
                  child: Column(
                    children: [
                      Text(
                        subject,
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.w800,
                          color: Color(0xFF154486),
                        ),
                      ),
                      if (weekId.isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Text(
                          'Weekly Quiz • $weekId',
                          style: TextStyle(fontSize: 12.5, color: Colors.grey.shade600),
                        ),
                      ],
                      const SizedBox(height: 18),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
                        decoration: BoxDecoration(
                          color: catBg,
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: catColor.withValues(alpha: 0.35), width: 1.5),
                        ),
                        child: Column(
                          children: [
                            Icon(_categoryIcon(category), color: catColor, size: 42),
                            const SizedBox(height: 8),
                            Text(
                              '$score / $total',
                              style: TextStyle(
                                fontSize: 38,
                                fontWeight: FontWeight.w900,
                                color: catColor,
                              ),
                            ),
                            Text(
                              '${percentage.toStringAsFixed(1)}% • $category',
                              style: TextStyle(
                                fontSize: 16,
                                fontWeight: FontWeight.bold,
                                color: catColor,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 16),
                      Row(
                        children: [
                          Expanded(
                            child: Container(
                              padding: const EdgeInsets.symmetric(vertical: 10),
                              decoration: BoxDecoration(
                                color: Colors.green.shade50,
                                borderRadius: BorderRadius.circular(14),
                              ),
                              child: Column(
                                children: [
                                  Text(
                                    '$correctCount',
                                    style: TextStyle(
                                      fontSize: 20,
                                      fontWeight: FontWeight.bold,
                                      color: Colors.green.shade800,
                                    ),
                                  ),
                                  Text(
                                    'Correct',
                                    style: TextStyle(fontSize: 12, color: Colors.green.shade700),
                                  ),
                                ],
                              ),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Container(
                              padding: const EdgeInsets.symmetric(vertical: 10),
                              decoration: BoxDecoration(
                                color: Colors.red.shade50,
                                borderRadius: BorderRadius.circular(14),
                              ),
                              child: Column(
                                children: [
                                  Text(
                                    '$incorrectCount',
                                    style: TextStyle(
                                      fontSize: 20,
                                      fontWeight: FontWeight.bold,
                                      color: Colors.red.shade800,
                                    ),
                                  ),
                                  Text(
                                    'Incorrect',
                                    style: TextStyle(fontSize: 12, color: Colors.red.shade700),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ],
                      ),
                      if (explanation.isNotEmpty) ...[
                        const SizedBox(height: 16),
                        Text(
                          explanation,
                          textAlign: TextAlign.center,
                          style: const TextStyle(fontSize: 13.5, height: 1.45, color: Color(0xFF102A43)),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 14),

              // Areas Needing Improvement & Recommendation Card
              Card(
                elevation: 6,
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
                color: Colors.white,
                child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Icon(Icons.lightbulb_outline_rounded, color: catColor, size: 22),
                          const SizedBox(width: 8),
                          const Expanded(
                            child: Text(
                              'Areas to Improve & Action Plan',
                              style: TextStyle(
                                fontSize: 15.5,
                                fontWeight: FontWeight.bold,
                                color: Color(0xFF154486),
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 10),
                      if (recommendation.isNotEmpty)
                        Text(
                          recommendation,
                          style: const TextStyle(fontSize: 13.5, height: 1.45, color: Color(0xFF0F2B5B)),
                        ),
                      if (weakTopics.isNotEmpty) ...[
                        const SizedBox(height: 12),
                        const Text(
                          'Topics Needing Revision:',
                          style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.bold, color: Colors.black54),
                        ),
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: weakTopics.map((topic) {
                            return Container(
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                              decoration: BoxDecoration(
                                color: Colors.red.shade50,
                                borderRadius: BorderRadius.circular(20),
                                border: Border.all(color: Colors.red.shade200),
                              ),
                              child: Text(
                                topic,
                                style: TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                  color: Colors.red.shade900,
                                ),
                              ),
                            );
                          }).toList(),
                        ),
                      ] else ...[
                        const SizedBox(height: 10),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                          decoration: BoxDecoration(
                            color: Colors.green.shade50,
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: Text(
                            'No weak topics detected — you answered every topic accurately!',
                            style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: Colors.green.shade800),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 14),

              // Question-by-Question Review
              if (questionResults.isNotEmpty)
                Card(
                  elevation: 6,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
                  color: Colors.white,
                  child: Padding(
                    padding: const EdgeInsets.all(18),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'Answer Review (10 Questions)',
                          style: TextStyle(
                            fontSize: 15.5,
                            fontWeight: FontWeight.bold,
                            color: Color(0xFF154486),
                          ),
                        ),
                        const SizedBox(height: 12),
                        ...questionResults.asMap().entries.map((entry) {
                          final idx = entry.key;
                          final q = entry.value;
                          final isCorrect = q['is_correct'] == true;
                          final options = (q['options'] as Map<String, dynamic>?) ?? {};
                          final studentAns = (q['student_answer'] ?? '').toString();
                          final correctAns = (q['correct_answer'] ?? '').toString();
                          final qExp = (q['explanation'] ?? '').toString();

                          return Container(
                            margin: const EdgeInsets.only(bottom: 12),
                            padding: const EdgeInsets.all(14),
                            decoration: BoxDecoration(
                              color: isCorrect ? Colors.green.shade50.withValues(alpha: 0.55) : Colors.red.shade50.withValues(alpha: 0.55),
                              borderRadius: BorderRadius.circular(14),
                              border: Border.all(
                                color: isCorrect ? Colors.green.shade200 : Colors.red.shade200,
                              ),
                            ),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Icon(
                                      isCorrect ? Icons.check_circle : Icons.cancel,
                                      color: isCorrect ? Colors.green.shade700 : Colors.red.shade700,
                                      size: 20,
                                    ),
                                    const SizedBox(width: 8),
                                    Expanded(
                                      child: Text(
                                        'Q${idx + 1}. ${q['question']}',
                                        style: const TextStyle(
                                          fontSize: 13.5,
                                          fontWeight: FontWeight.w700,
                                          color: Color(0xFF102A43),
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  'Topic: ${q['topic'] ?? subject}',
                                  style: TextStyle(fontSize: 11.5, color: Colors.grey.shade700, fontWeight: FontWeight.w600),
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  'Your Answer: $studentAns (${options[studentAns] ?? ''})',
                                  style: TextStyle(
                                    fontSize: 12.5,
                                    fontWeight: FontWeight.w600,
                                    color: isCorrect ? Colors.green.shade900 : Colors.red.shade900,
                                  ),
                                ),
                                if (!isCorrect) ...[
                                  const SizedBox(height: 3),
                                  Text(
                                    'Correct Answer: $correctAns (${options[correctAns] ?? ''})',
                                    style: TextStyle(
                                      fontSize: 12.5,
                                      fontWeight: FontWeight.bold,
                                      color: Colors.green.shade800,
                                    ),
                                  ),
                                ],
                                if (qExp.isNotEmpty) ...[
                                  const SizedBox(height: 6),
                                  Text(
                                    qExp,
                                    style: TextStyle(fontSize: 12, color: Colors.grey.shade800, height: 1.35),
                                  ),
                                ],
                              ],
                            ),
                          );
                        }),
                      ],
                    ),
                  ),
                ),

              const SizedBox(height: 18),
              SizedBox(
                width: double.infinity,
                height: 50,
                child: ElevatedButton.icon(
                  style: ElevatedButton.styleFrom(
                    backgroundColor: Colors.white,
                    foregroundColor: const Color(0xFF154486),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
                  ),
                  icon: const Icon(Icons.arrow_back),
                  label: const Text('Back to Weekly Quizzes', style: TextStyle(fontWeight: FontWeight.bold)),
                  onPressed: () => Navigator.of(context).pop(true),
                ),
              ),
              const SizedBox(height: 12),
            ],
          ),
        ),
      ),
    );
  }
}
