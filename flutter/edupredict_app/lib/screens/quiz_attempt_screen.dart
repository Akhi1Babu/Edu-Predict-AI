import 'package:flutter/material.dart';
import '../services/quiz_service.dart';
import 'quiz_result_screen.dart';

class QuizAttemptScreen extends StatefulWidget {
  final String subject;

  const QuizAttemptScreen({
    super.key,
    required this.subject,
  });

  @override
  State<QuizAttemptScreen> createState() => _QuizAttemptScreenState();
}

class _QuizAttemptScreenState extends State<QuizAttemptScreen> {
  bool _isLoading = true;
  bool _isSubmitting = false;
  String? _errorMessage;

  Map<String, dynamic>? _quiz;
  List<Map<String, dynamic>> _questions = [];
  final Map<String, String> _selectedAnswers = {};
  int _currentIndex = 0;

  @override
  void initState() {
    super.initState();
    _loadQuiz();
  }

  Future<void> _loadQuiz() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });
    try {
      final data = await QuizService.fetchWeeklyQuiz(widget.subject);
      if (!mounted) return;

      if (data['already_submitted'] == true && data['result'] is Map<String, dynamic>) {
        // Redirect straight to existing graded result; duplicate attempts are blocked
        Navigator.of(context).pushReplacement(
          MaterialPageRoute(
            builder: (_) => QuizResultScreen(result: data['result'] as Map<String, dynamic>),
          ),
        );
        return;
      }

      final quiz = data['quiz'] as Map<String, dynamic>;
      final rawQuestions = (quiz['questions'] as List<dynamic>).cast<Map<String, dynamic>>();

      setState(() {
        _quiz = quiz;
        _questions = rawQuestions;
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

  Future<void> _submitQuiz() async {
    if (_quiz == null || _isSubmitting) return;

    if (_selectedAnswers.length < _questions.length) {
      final unanswered = <int>[];
      for (int i = 0; i < _questions.length; i++) {
        if (!_selectedAnswers.containsKey(_questions[i]['id'])) {
          unanswered.add(i + 1);
        }
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Please answer all 10 questions first. Remaining: Q${unanswered.join(', Q')}'),
        ),
      );
      return;
    }

    setState(() => _isSubmitting = true);

    try {
      final result = await QuizService.submitQuiz(
        _quiz!['quiz_id'].toString(),
        _selectedAnswers,
      );
      if (!mounted) return;
      Navigator.of(context).pushReplacement(
        MaterialPageRoute(builder: (_) => QuizResultScreen(result: result)),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Submission error: ${e.toString().replaceFirst('Exception: ', '')}')),
      );
      setState(() => _isSubmitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFF15366D),
      appBar: AppBar(
        title: Text(
          widget.subject,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17),
        ),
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
        child: _isLoading
            ? const Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    CircularProgressIndicator(color: Colors.white),
                    SizedBox(height: 14),
                    Text(
                      'Preparing your 10-question weekly quiz...',
                      style: TextStyle(color: Colors.white70, fontSize: 14),
                    ),
                  ],
                ),
              )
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
                              const Icon(Icons.error_outline, color: Colors.red, size: 42),
                              const SizedBox(height: 12),
                              Text(
                                _errorMessage!,
                                textAlign: TextAlign.center,
                                style: const TextStyle(fontSize: 14, color: Colors.black87),
                              ),
                              const SizedBox(height: 16),
                              ElevatedButton.icon(
                                onPressed: _loadQuiz,
                                icon: const Icon(Icons.refresh),
                                label: const Text('Retry'),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  )
                : _buildQuestionBody(),
      ),
    );
  }

  Widget _buildQuestionBody() {
    if (_questions.isEmpty) {
      return const Center(
        child: Text('No questions available for this quiz.', style: TextStyle(color: Colors.white)),
      );
    }

    final currentQ = _questions[_currentIndex];
    final qId = currentQ['id'].toString();
    final options = (currentQ['options'] as Map<String, dynamic>?) ?? {};
    final selectedOpt = _selectedAnswers[qId];
    final weekId = (_quiz?['week_id'] ?? '').toString();
    final progress = (_currentIndex + 1) / _questions.length;

    return Column(
      children: [
        // Progress Header
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    'Question ${_currentIndex + 1} of ${_questions.length}',
                    style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 15),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.18),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(
                      '$weekId • ${_selectedAnswers.length}/${_questions.length} Answered',
                      style: const TextStyle(color: Colors.white, fontSize: 11.5, fontWeight: FontWeight.w600),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: LinearProgressIndicator(
                  value: progress,
                  minHeight: 8,
                  backgroundColor: Colors.white.withValues(alpha: 0.22),
                  valueColor: const AlwaysStoppedAnimation<Color>(Colors.amber),
                ),
              ),
              const SizedBox(height: 10),
              // Question Number Stepper Pills
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(
                  children: List.generate(_questions.length, (i) {
                    final itemQid = _questions[i]['id'].toString();
                    final isAnswered = _selectedAnswers.containsKey(itemQid);
                    final isActive = i == _currentIndex;
                    return GestureDetector(
                      onTap: () => setState(() => _currentIndex = i),
                      child: Container(
                        width: 32,
                        height: 32,
                        margin: const EdgeInsets.only(right: 6),
                        decoration: BoxDecoration(
                          color: isActive
                              ? Colors.amber
                              : isAnswered
                                  ? Colors.green.shade400
                                  : Colors.white.withValues(alpha: 0.2),
                          shape: BoxShape.circle,
                          border: Border.all(
                            color: isActive ? Colors.white : Colors.transparent,
                            width: 2,
                          ),
                        ),
                        child: Center(
                          child: Text(
                            '${i + 1}',
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.bold,
                              color: isActive ? const Color(0xFF15366D) : Colors.white,
                            ),
                          ),
                        ),
                      ),
                    );
                  }),
                ),
              ),
            ],
          ),
        ),

        // Question & Options Card
        Expanded(
          child: SingleChildScrollView(
            physics: const BouncingScrollPhysics(),
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
            child: Card(
              elevation: 8,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24)),
              color: Colors.white,
              child: Padding(
                padding: const EdgeInsets.all(20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                      decoration: BoxDecoration(
                        color: const Color(0xFF154486).withValues(alpha: 0.1),
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Text(
                        (currentQ['topic'] ?? widget.subject).toString(),
                        style: const TextStyle(
                          fontSize: 11.5,
                          fontWeight: FontWeight.bold,
                          color: Color(0xFF154486),
                        ),
                      ),
                    ),
                    const SizedBox(height: 14),
                    Text(
                      currentQ['question'].toString(),
                      style: const TextStyle(
                        fontSize: 16.5,
                        fontWeight: FontWeight.w700,
                        height: 1.4,
                        color: Color(0xFF0F2B5B),
                      ),
                    ),
                    const SizedBox(height: 18),
                    ...['A', 'B', 'C', 'D'].map((optKey) {
                      final optText = (options[optKey] ?? '').toString();
                      final isSelected = selectedOpt == optKey;
                      return GestureDetector(
                        onTap: _isSubmitting
                            ? null
                            : () {
                                setState(() {
                                  _selectedAnswers[qId] = optKey;
                                });
                              },
                        child: Container(
                          margin: const EdgeInsets.only(bottom: 12),
                          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
                          decoration: BoxDecoration(
                            color: isSelected
                                ? const Color(0xFF154486).withValues(alpha: 0.1)
                                : const Color(0xFFF6F8FC),
                            borderRadius: BorderRadius.circular(16),
                            border: Border.all(
                              color: isSelected ? const Color(0xFF154486) : Colors.blueGrey.shade100,
                              width: isSelected ? 2 : 1,
                            ),
                          ),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Container(
                                width: 28,
                                height: 28,
                                decoration: BoxDecoration(
                                  color: isSelected ? const Color(0xFF154486) : Colors.white,
                                  shape: BoxShape.circle,
                                  border: Border.all(
                                    color: isSelected ? const Color(0xFF154486) : Colors.grey.shade400,
                                  ),
                                ),
                                child: Center(
                                  child: Text(
                                    optKey,
                                    style: TextStyle(
                                      fontWeight: FontWeight.bold,
                                      fontSize: 13,
                                      color: isSelected ? Colors.white : const Color(0xFF154486),
                                    ),
                                  ),
                                ),
                              ),
                              const SizedBox(width: 12),
                              Expanded(
                                child: Text(
                                  optText,
                                  style: TextStyle(
                                    fontSize: 14,
                                    height: 1.35,
                                    fontWeight: isSelected ? FontWeight.w700 : FontWeight.w500,
                                    color: const Color(0xFF102A43),
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      );
                    }),
                  ],
                ),
              ),
            ),
          ),
        ),

        // Navigation Footer
        SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 14),
            child: Row(
              children: [
                if (_currentIndex > 0)
                  Expanded(
                    child: SizedBox(
                      height: 48,
                      child: OutlinedButton.icon(
                        style: OutlinedButton.styleFrom(
                          foregroundColor: Colors.white,
                          side: const BorderSide(color: Colors.white70),
                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                        ),
                        icon: const Icon(Icons.chevron_left),
                        label: const Text('Previous', style: TextStyle(fontWeight: FontWeight.bold)),
                        onPressed: _isSubmitting ? null : () => setState(() => _currentIndex--),
                      ),
                    ),
                  ),
                if (_currentIndex > 0) const SizedBox(width: 12),
                Expanded(
                  flex: 2,
                  child: SizedBox(
                    height: 48,
                    child: _currentIndex < _questions.length - 1
                        ? ElevatedButton.icon(
                            style: ElevatedButton.styleFrom(
                              backgroundColor: Colors.amber,
                              foregroundColor: const Color(0xFF15366D),
                              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                            ),
                            icon: const Icon(Icons.chevron_right),
                            label: const Text('Next Question', style: TextStyle(fontWeight: FontWeight.bold)),
                            onPressed: () => setState(() => _currentIndex++),
                          )
                        : ElevatedButton.icon(
                            style: ElevatedButton.styleFrom(
                              backgroundColor: Colors.green.shade600,
                              foregroundColor: Colors.white,
                              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                            ),
                            icon: _isSubmitting
                                ? const SizedBox(
                                    width: 18,
                                    height: 18,
                                    child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2),
                                  )
                                : const Icon(Icons.check_circle_outline),
                            label: Text(
                              _isSubmitting ? 'GRADING QUIZ...' : 'SUBMIT QUIZ',
                              style: const TextStyle(fontWeight: FontWeight.bold),
                            ),
                            onPressed: _isSubmitting ? null : _submitQuiz,
                          ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}
