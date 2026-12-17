import 'dart:convert';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:http/http.dart' as http;
import 'backend_service.dart';

class QuizService {
  static Future<Map<String, String>> _authHeaders({bool jsonContent = false}) async {
    final headers = <String, String>{};
    if (jsonContent) {
      headers['Content-Type'] = 'application/json';
    }
    try {
      final token = await FirebaseAuth.instance.currentUser?.getIdToken();
      if (token != null && token.isNotEmpty) {
        headers['Authorization'] = 'Bearer $token';
      }
    } catch (_) {}
    return headers;
  }

  static String _requireStudentId() {
    final uid = FirebaseAuth.instance.currentUser?.uid;
    if (uid == null || uid.isEmpty) {
      throw Exception('User session not found. Please log in again.');
    }
    return uid;
  }

  static String _extractError(http.Response response) {
    try {
      final body = jsonDecode(response.body);
      if (body is Map && body['detail'] != null) {
        return body['detail'].toString();
      }
    } catch (_) {}
    return 'Server error (${response.statusCode})';
  }

  static Future<Map<String, dynamic>> fetchSubjectsOverview({List<String>? subjects}) async {
    final uid = _requireStudentId();
    final queryParams = <String, String>{'student_id': uid};
    if (subjects != null && subjects.isNotEmpty) {
      queryParams['subjects'] = subjects.join(',');
    }
    final uri = Uri.parse('${BackendService.url}/quizzes/subjects').replace(queryParameters: queryParams);
    final headers = await _authHeaders();
    final response = await http.get(uri, headers: headers).timeout(const Duration(seconds: 25));
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception(_extractError(response));
  }

  static Future<Map<String, dynamic>> fetchWeeklyQuiz(String subjectId) async {
    final uid = _requireStudentId();
    final encodedSubj = Uri.encodeComponent(subjectId);
    final uri = Uri.parse('${BackendService.url}/quizzes/$encodedSubj/weekly')
        .replace(queryParameters: {'student_id': uid});
    final headers = await _authHeaders();
    final response = await http.get(uri, headers: headers).timeout(const Duration(seconds: 35));
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception(_extractError(response));
  }

  static Future<Map<String, dynamic>> submitQuiz(
    String quizId,
    Map<String, String> answers,
  ) async {
    final uid = _requireStudentId();
    final encodedQuiz = Uri.encodeComponent(quizId);
    final uri = Uri.parse('${BackendService.url}/quizzes/$encodedQuiz/submit');
    final headers = await _authHeaders(jsonContent: true);
    final response = await http
        .post(
          uri,
          headers: headers,
          body: jsonEncode({
            'student_id': uid,
            'answers': answers,
          }),
        )
        .timeout(const Duration(seconds: 25));

    if (response.statusCode == 200) {
      final decoded = jsonDecode(response.body) as Map<String, dynamic>;
      final result = decoded['result'] as Map<String, dynamic>;
      // Mirror graded attempt to Firestore subcollection asynchronously (non-blocking)
      try {
        await FirebaseFirestore.instance
            .collection('student_records')
            .doc(uid)
            .collection('quiz_attempts')
            .doc(quizId)
            .set(result, SetOptions(merge: true));
      } catch (_) {}
      return result;
    }

    if (response.statusCode == 409) {
      final decoded = jsonDecode(response.body) as Map<String, dynamic>;
      if (decoded['existing_result'] is Map<String, dynamic>) {
        return decoded['existing_result'] as Map<String, dynamic>;
      }
      throw Exception(decoded['detail'] ?? 'Quiz already submitted for this week.');
    }

    throw Exception(_extractError(response));
  }

  static Future<Map<String, dynamic>> fetchPreviousResult(String subjectId) async {
    final uid = _requireStudentId();
    final encodedSubj = Uri.encodeComponent(subjectId);
    final uri = Uri.parse('${BackendService.url}/quizzes/$encodedSubj/previous-result')
        .replace(queryParameters: {'student_id': uid});
    final headers = await _authHeaders();
    final response = await http.get(uri, headers: headers).timeout(const Duration(seconds: 20));
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception(_extractError(response));
  }

  static Future<Map<String, dynamic>> fetchHistory({String? subjectId}) async {
    final uid = _requireStudentId();
    final params = <String, String>{'student_id': uid};
    if (subjectId != null && subjectId.isNotEmpty) {
      params['subject_id'] = subjectId;
    }
    final uri = Uri.parse('${BackendService.url}/quizzes/history').replace(queryParameters: params);
    final headers = await _authHeaders();
    final response = await http.get(uri, headers: headers).timeout(const Duration(seconds: 25));
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception(_extractError(response));
  }
}
