import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:http/http.dart' as http;
import '../services/backend_service.dart';

class _ChatMessage {
  final String role; // 'user' or 'assistant'
  final String text;
  final List<String> sources;
  final bool llmUsed;

  const _ChatMessage({
    required this.role,
    required this.text,
    this.sources = const [],
    this.llmUsed = false,
  });
}

class RecommendationChatScreen extends StatefulWidget {
  final String subject;
  final double predictedScore;
  final List<String> recommendations;
  final Map<String, dynamic> studentData;

  const RecommendationChatScreen({
    super.key,
    required this.subject,
    required this.predictedScore,
    required this.recommendations,
    this.studentData = const {},
  });

  @override
  State<RecommendationChatScreen> createState() => _RecommendationChatScreenState();
}

class _RecommendationChatScreenState extends State<RecommendationChatScreen> {
  final _messageController = TextEditingController();
  final _scrollController = ScrollController();
  final List<_ChatMessage> _messages = [];
  Map<String, String> _cachedGuidelines = {};
  bool _isSending = false;

  final List<String> _quickPrompts = const [
    'Why did I get these recommendations?',
    'Build me a weekly study plan',
    'How do I improve my attendance & labs?',
    'Which syllabus topics should I focus on first?',
  ];

  @override
  void initState() {
    super.initState();
    _initWelcomeMessage();
    _prefetchSubjectGuidelines();
  }

  @override
  void dispose() {
    _messageController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  void _initWelcomeMessage() {
    final recSummary = widget.recommendations.isNotEmpty
        ? widget.recommendations.asMap().entries.map((e) => '${e.key + 1}. ${e.value}').join('\n')
        : 'No recommendations generated yet.';

    _messages.add(
      _ChatMessage(
        role: 'assistant',
        text:
            'Hi! I am your EduPredict AI Mentor for ${widget.subject} '
            '(Predicted Score: ${widget.predictedScore.toStringAsFixed(1)}%).\n\n'
            'Here are your active recommendations:\n$recSummary\n\n'
            'Ask me anything about why these were suggested, how to schedule your week, '
            'or which university syllabus modules to prioritize!',
      ),
    );
  }

  Future<void> _prefetchSubjectGuidelines() async {
    try {
      final docs = await FirebaseFirestore.instance.collection('subject_guidelines').get();
      final map = <String, String>{};
      for (final d in docs.docs) {
        final data = d.data();
        final text = (data['textContent'] ?? data['text'] ?? '').toString().trim();
        if (text.isNotEmpty) {
          map[d.id] = text;
        }
      }
      if (mounted) {
        _cachedGuidelines = map;
      }
    } catch (_) {}
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 280),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _sendMessage([String? presetText]) async {
    final rawText = (presetText ?? _messageController.text).trim();
    if (rawText.isEmpty || _isSending) return;

    if (presetText == null) {
      _messageController.clear();
    }

    // Build prior conversation history (skip the synthetic welcome banner at index 0)
    final historyPayload = _messages
        .skip(1)
        .map((m) => {'role': m.role, 'content': m.text})
        .toList();

    setState(() {
      _messages.add(_ChatMessage(role: 'user', text: rawText));
      _isSending = true;
    });
    _scrollToBottom();

    try {
      final userId = FirebaseAuth.instance.currentUser?.uid;
      final url = Uri.parse('${BackendService.url}/chat');
      final response = await http
          .post(
            url,
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({
              'student_id': userId,
              'subject': widget.subject,
              'message': rawText,
              'predicted_score': widget.predictedScore,
              'recommendations': widget.recommendations,
              'student_data': widget.studentData,
              'history': historyPayload,
              if (_cachedGuidelines.isNotEmpty) 'subjectGuidelines': _cachedGuidelines,
            }),
          )
          .timeout(const Duration(seconds: 35));

      if (!mounted) return;

      if (response.statusCode == 200) {
        final data = jsonDecode(response.body) as Map<String, dynamic>;
        final reply = (data['reply'] ?? 'No response received.').toString().trim();
        final sources = (data['retrieved_context'] as List<dynamic>?)
                ?.map((e) => e.toString())
                .toList() ??
            const <String>[];
        final llmUsed = data['llm_used'] == true;

        setState(() {
          _messages.add(
            _ChatMessage(
              role: 'assistant',
              text: reply,
              sources: sources,
              llmUsed: llmUsed,
            ),
          );
        });
      } else {
        setState(() {
          _messages.add(
            _ChatMessage(
              role: 'assistant',
              text: 'Unable to reach AI Mentor right now (Server ${response.statusCode}). Please try again in a moment.',
            ),
          );
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _messages.add(
          _ChatMessage(
            role: 'assistant',
            text: 'Connection error while contacting AI Mentor: $e',
          ),
        );
      });
    } finally {
      if (mounted) {
        setState(() => _isSending = false);
        _scrollToBottom();
      }
    }
  }

  void _resetChat() {
    setState(() {
      _messages.clear();
      _initWelcomeMessage();
    });
  }

  Color _scoreBadgeColor(double score) {
    if (score < 70) return Colors.red.shade100;
    if (score < 85) return Colors.amber.shade100;
    return Colors.green.shade100;
  }

  Color _scoreTextColor(double score) {
    if (score < 70) return Colors.red.shade900;
    if (score < 85) return Colors.amber.shade900;
    return Colors.green.shade900;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF3F6FC),
      appBar: AppBar(
        backgroundColor: const Color(0xFF15366D),
        foregroundColor: Colors.white,
        elevation: 0,
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'AI Academic Mentor',
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
            ),
            Text(
              widget.subject,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 12, color: Colors.white70),
            ),
          ],
        ),
        actions: [
          Container(
            margin: const EdgeInsets.symmetric(vertical: 12, horizontal: 4),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            decoration: BoxDecoration(
              color: _scoreBadgeColor(widget.predictedScore),
              borderRadius: BorderRadius.circular(14),
            ),
            child: Center(
              child: Text(
                '${widget.predictedScore.toStringAsFixed(1)}%',
                style: TextStyle(
                  color: _scoreTextColor(widget.predictedScore),
                  fontWeight: FontWeight.bold,
                  fontSize: 12,
                ),
              ),
            ),
          ),
          IconButton(
            icon: const Icon(Icons.refresh),
            tooltip: 'Reset Conversation',
            onPressed: _isSending ? null : _resetChat,
          ),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: ListView.builder(
              controller: _scrollController,
              padding: const EdgeInsets.fromLTRB(14, 16, 14, 12),
              itemCount: _messages.length + (_isSending ? 1 : 0),
              itemBuilder: (context, index) {
                if (_isSending && index == _messages.length) {
                  return _buildTypingIndicator();
                }
                final msg = _messages[index];
                return _buildMessageBubble(msg, isInitial: index == 0);
              },
            ),
          ),

          // Quick starter question chips
          Container(
            width: double.infinity,
            padding: const EdgeInsets.only(top: 6, bottom: 4),
            color: Colors.white,
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Row(
                children: _quickPrompts.map((prompt) {
                  return Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ActionChip(
                      backgroundColor: const Color(0xFF154486).withValues(alpha: 0.08),
                      side: BorderSide(color: const Color(0xFF154486).withValues(alpha: 0.2)),
                      label: Text(
                        prompt,
                        style: const TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                          color: Color(0xFF154486),
                        ),
                      ),
                      onPressed: _isSending ? null : () => _sendMessage(prompt),
                    ),
                  );
                }).toList(),
              ),
            ),
          ),

          // Input Bar
          SafeArea(
            top: false,
            child: Container(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
              decoration: BoxDecoration(
                color: Colors.white,
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.06),
                    blurRadius: 8,
                    offset: const Offset(0, -2),
                  ),
                ],
              ),
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _messageController,
                      textInputAction: TextInputAction.send,
                      maxLines: 3,
                      minLines: 1,
                      onSubmitted: (_) => _sendMessage(),
                      decoration: InputDecoration(
                        hintText: 'Ask about your recommendations or study plan...',
                        hintStyle: TextStyle(fontSize: 13, color: Colors.grey.shade500),
                        filled: true,
                        fillColor: const Color(0xFFF4F7FB),
                        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(24),
                          borderSide: BorderSide(color: Colors.blueGrey.shade100),
                        ),
                        enabledBorder: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(24),
                          borderSide: BorderSide(color: Colors.blueGrey.shade100),
                        ),
                        focusedBorder: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(24),
                          borderSide: const BorderSide(color: Color(0xFF1D61E7), width: 1.5),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  CircleAvatar(
                    radius: 23,
                    backgroundColor: _isSending ? Colors.grey.shade400 : const Color(0xFF154486),
                    child: IconButton(
                      icon: const Icon(Icons.send_rounded, color: Colors.white, size: 20),
                      onPressed: _isSending ? null : () => _sendMessage(),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTypingIndicator() {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(bottom: 12, right: 64),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: const Color(0xFF154486).withValues(alpha: 0.12)),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: const [
            SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2, color: Color(0xFF154486)),
            ),
            SizedBox(width: 10),
            Text(
              'Analyzing guidelines & preparing advice...',
              style: TextStyle(fontSize: 13, color: Color(0xFF154486), fontWeight: FontWeight.w500),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildMessageBubble(_ChatMessage msg, {bool isInitial = false}) {
    final isUser = msg.role == 'user';
    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: BoxConstraints(
          maxWidth: MediaQuery.of(context).size.width * 0.84,
        ),
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: isUser ? const Color(0xFF154486) : Colors.white,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(18),
            topRight: const Radius.circular(18),
            bottomLeft: Radius.circular(isUser ? 18 : 4),
            bottomRight: Radius.circular(isUser ? 4 : 18),
          ),
          boxShadow: [
            BoxShadow(
              color: Colors.black.withValues(alpha: 0.05),
              blurRadius: 6,
              offset: const Offset(0, 2),
            ),
          ],
          border: isUser
              ? null
              : Border.all(color: const Color(0xFF154486).withValues(alpha: 0.12)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (!isUser) ...[
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.auto_awesome, size: 15, color: Color(0xFF1D61E7)),
                  const SizedBox(width: 6),
                  Text(
                    isInitial
                        ? 'EduPredict AI Mentor'
                        : (msg.llmUsed ? 'Gemini + Hybrid RAG' : 'Hybrid RAG Guidance'),
                    style: const TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.bold,
                      color: Color(0xFF1D61E7),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
            ],
            SelectableText(
              msg.text,
              style: TextStyle(
                fontSize: 13.5,
                height: 1.45,
                color: isUser ? Colors.white : const Color(0xFF102A43),
              ),
            ),
            if (!isUser && msg.sources.isNotEmpty) ...[
              const SizedBox(height: 8),
              Theme(
                data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
                child: ExpansionTile(
                  tilePadding: EdgeInsets.zero,
                  childrenPadding: const EdgeInsets.only(top: 4),
                  dense: true,
                  visualDensity: VisualDensity.compact,
                  title: Text(
                    'Referenced University Guidelines (${msg.sources.length})',
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: Colors.grey.shade700,
                    ),
                  ),
                  children: msg.sources.map((src) {
                    return Container(
                      width: double.infinity,
                      margin: const EdgeInsets.only(bottom: 6),
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: const Color(0xFFF4F7FB),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Text(
                        '• $src',
                        style: TextStyle(fontSize: 11.5, color: Colors.grey.shade800, height: 1.35),
                      ),
                    );
                  }).toList(),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
