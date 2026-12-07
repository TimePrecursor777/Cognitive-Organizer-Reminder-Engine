package com.timeprecursor.core

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.time.OffsetDateTime

// ---- What CORE on the PC sends (see desktop/core/phone_api.py) ----

data class TaskItem(
    val id: Int,
    val title: String,
    val due: OffsetDateTime?,
    val parentId: Int?,
    val priority: Int,
    val minutes: Int,
    val waiting: Boolean = false, // added on the phone, not sent to the PC yet
)

data class EventItem(
    val id: String,
    val title: String,
    val start: OffsetDateTime,
    val end: OffsetDateTime,
    val allDay: Boolean,
    val location: String,
)

data class ReminderItem(
    val key: String,
    val at: OffsetDateTime,
    val title: String,
    val message: String,
    val taskId: Int?,
)

data class CoreState(
    val tasks: List<TaskItem>,
    val events: List<EventItem>,
    val reminders: List<ReminderItem>,
) {
    companion object {
        val EMPTY = CoreState(emptyList(), emptyList(), emptyList())

        fun parse(text: String): CoreState {
            val o = JSONObject(text)
            return CoreState(
                tasks = o.getJSONArray("tasks").objects().map {
                    TaskItem(
                        id = it.getInt("id"),
                        title = it.getString("title"),
                        due = it.optTime("due"),
                        parentId = if (it.isNull("parent_id")) null else it.getInt("parent_id"),
                        priority = it.optInt("priority", 2),
                        minutes = it.optInt("minutes", 5),
                    )
                },
                events = o.getJSONArray("events").objects().map {
                    EventItem(
                        id = it.getString("id"),
                        title = it.getString("title"),
                        start = OffsetDateTime.parse(it.getString("start")),
                        end = OffsetDateTime.parse(it.getString("end")),
                        allDay = it.optBoolean("all_day"),
                        location = it.optString("location"),
                    )
                },
                reminders = o.getJSONArray("reminders").objects().map {
                    ReminderItem(
                        key = it.getString("key"),
                        at = OffsetDateTime.parse(it.getString("at")),
                        title = it.getString("title"),
                        message = it.getString("message"),
                        taskId = if (it.isNull("task_id")) null else it.getInt("task_id"),
                    )
                },
            )
        }
    }
}

private fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

private fun JSONObject.optTime(key: String): OffsetDateTime? =
    if (isNull(key)) null else OffsetDateTime.parse(getString(key))

// ---- Talking to CORE ----

/** CORE answered, but said no (wrong code, bad date...). */
class CoreRefused(val status: Int, message: String) : Exception(message)

class CoreApi(address: String, private val code: String) {
    private val base: String = run {
        var a = address.trim().removePrefix("http://").removePrefix("https://").trimEnd('/')
        if (!a.contains(':')) a += ":8766"
        "http://$a"
    }

    fun get(path: String): String = call(path, null)

    fun post(path: String, body: JSONObject): String = call(path, body.toString())

    private fun call(path: String, body: String?): String {
        val conn = URL(base + path).openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = 5000
            conn.readTimeout = 15000
            conn.setRequestProperty("Authorization", "Bearer $code")
            if (body != null) {
                conn.requestMethod = "POST"
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toByteArray()) }
            }
            val status = conn.responseCode
            val stream = if (status in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (status !in 200..299) {
                val msg = try { JSONObject(text).optString("error") } catch (e: Exception) { "" }
                throw CoreRefused(status, msg.ifBlank { "CORE said no ($status)." })
            }
            return text
        } finally {
            conn.disconnect()
        }
    }
}

// ---- What the phone remembers ----

class CoreStore(context: Context) {
    private val prefs = context.getSharedPreferences("core", Context.MODE_PRIVATE)

    var address: String
        get() = prefs.getString("address", "") ?: ""
        set(v) = prefs.edit().putString("address", v).apply()

    var code: String
        get() = prefs.getString("code", "") ?: ""
        set(v) = prefs.edit().putString("code", v).apply()

    /** The last state CORE sent, kept so the app and reminders work while the PC can't be reached. */
    var stateJson: String
        get() = prefs.getString("state", "") ?: ""
        set(v) = prefs.edit().putString("state", v).apply()

    var lastSync: Long
        get() = prefs.getLong("last_sync", 0)
        set(v) = prefs.edit().putLong("last_sync", v).apply()

    var lastError: String
        get() = prefs.getString("last_error", "") ?: ""
        set(v) = prefs.edit().putString("last_error", v).apply()

    var scheduledIds: Set<String>
        get() = prefs.getStringSet("scheduled", emptySet()) ?: emptySet()
        set(v) = prefs.edit().putStringSet("scheduled", v).apply()

    val paired: Boolean get() = address.isNotBlank() && code.isNotBlank()

    /** Changes made on the phone that still need to reach the PC, oldest first. */
    val pending: List<JSONObject>
        get() = JSONArray(prefs.getString("pending", "[]")).objects()

    private fun savePending(ops: List<JSONObject>) {
        prefs.edit().putString("pending", JSONArray(ops).toString()).commit()
    }

    fun queue(path: String, body: JSONObject) = synchronized(LOCK) {
        savePending(pending + JSONObject().put("path", path).put("body", body))
    }

    /** Called once the oldest change has reached the PC (or the PC refused it). */
    fun dropOldest() = synchronized(LOCK) {
        savePending(pending.drop(1))
    }

    companion object {
        private val LOCK = Any()
    }

    fun cached(): CoreState =
        try { if (stateJson.isBlank()) CoreState.EMPTY else CoreState.parse(stateJson) } catch (e: Exception) { CoreState.EMPTY }

    /** The cached state with the phone's own not-yet-sent changes laid on top. */
    fun view(): CoreState {
        val state = cached()
        val ops = pending
        val doneIds = ops.filter { it.getString("path") == "/phone/task/done" }
            .map { it.getJSONObject("body").getInt("id") }.toSet()
        val added = ops.filter { it.getString("path") == "/phone/task/add" }.mapIndexed { i, op ->
            val b = op.getJSONObject("body")
            TaskItem(-(i + 1), b.getString("title"), b.optString("due_iso").takeIf { it.isNotBlank() }
                ?.let { OffsetDateTime.parse(it) }, null, 2, 5, waiting = true)
        }
        return state.copy(
            tasks = added + state.tasks.filter { it.id !in doneIds && it.parentId !in doneIds },
            reminders = state.reminders.filter { it.taskId == null || it.taskId !in doneIds },
        )
    }

    fun forget() {
        prefs.edit().clear().apply()
    }
}

// ---- Syncing ----

object Sync {
    /** Send the phone's changes, then fetch the latest. Returns null if it worked, else a friendly reason. */
    @Synchronized
    fun run(context: Context): String? {
        val store = CoreStore(context)
        if (!store.paired) return "Not paired yet."
        val api = CoreApi(store.address, store.code)
        val error = try {
            while (true) {
                val op = store.pending.firstOrNull() ?: break
                try {
                    api.post(op.getString("path"), op.getJSONObject("body"))
                } catch (e: CoreRefused) {
                    if (e.status == 401) throw e // wrong code: keep everything for later
                    // otherwise CORE rejected this one change (e.g. task already deleted): drop it
                }
                store.dropOldest()
            }
            val text = api.get("/phone/state")
            CoreState.parse(text) // make sure it reads before replacing the saved copy
            store.stateJson = text
            store.lastSync = System.currentTimeMillis()
            null
        } catch (e: CoreRefused) {
            if (e.status == 401) "CORE didn't accept the pairing code. Pair again from the panel's Routines tab." else e.message
        } catch (e: IOException) {
            "Can't reach CORE at ${store.address}. Is the PC on, with CORE running? Away from home, turn on Tailscale."
        } catch (e: Exception) {
            "Something went wrong: ${e.message}"
        }
        store.lastError = error ?: ""
        Reminders.schedule(context, store.view())
        return error
    }
}
