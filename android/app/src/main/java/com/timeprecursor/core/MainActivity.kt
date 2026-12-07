package com.timeprecursor.core

import android.Manifest
import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings as AndroidSettings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val Green = Color(0xFF3ECF7D)
private val Amber = Color(0xFFF0A92E)
private val Red = Color(0xFFFF6470)

private val CoreColors = darkColorScheme(
    primary = Green,
    onPrimary = Color(0xFF07140D),
    background = Color(0xFF10141A),
    surface = Color(0xFF10141A),
    surfaceVariant = Color(0xFF1A2029),
    error = Red,
)

class MainActivity : ComponentActivity() {
    private val resumed = mutableIntStateOf(0)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Reminders.ensureChannel(this)
        setContent {
            MaterialTheme(colorScheme = CoreColors) {
                App(resumed.intValue)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        resumed.intValue += 1 // fetch fresh data whenever the app comes back to the front
    }
}

@Composable
fun App(resumeTick: Int) {
    val context = LocalContext.current
    val store = remember { CoreStore(context) }
    var paired by remember { mutableStateOf(store.paired) }

    val askNotify = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= 33) askNotify.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    if (paired) {
        HomeScreen(store, resumeTick, onUnpair = { paired = false })
    } else {
        SetupScreen(store, onPaired = { paired = true })
    }
}

// ---------------- Pairing ----------------

@Composable
fun SetupScreen(store: CoreStore, onPaired: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var address by remember { mutableStateOf(store.address) }
    var code by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }

    Column(
        Modifier.fillMaxSize().padding(24.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Spacer(Modifier.height(24.dp))
        Text("CORE", style = MaterialTheme.typography.headlineLarge, color = Green, fontWeight = FontWeight.Bold)
        Text(
            "Connect to CORE on your PC. In the CORE panel on the PC, open the Routines tab and press " +
                "\"Pair a phone\". Then type the address and code it shows.",
            color = MaterialTheme.colorScheme.onBackground,
        )
        OutlinedTextField(
            value = address, onValueChange = { address = it.trim() },
            label = { Text("Address, e.g. 192.168.1.20:8766") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = code, onValueChange = { code = it.trim() },
            label = { Text("Code") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii),
            modifier = Modifier.fillMaxWidth(),
        )
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        Button(
            enabled = !busy && address.isNotBlank() && code.isNotBlank(),
            onClick = {
                busy = true
                error = ""
                store.address = address
                store.code = code
                scope.launch {
                    val err = withContext(Dispatchers.IO) { Sync.run(context) }
                    busy = false
                    if (err == null) {
                        Background.start(context)
                        onPaired()
                    } else {
                        store.code = ""
                        error = err
                    }
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Connect") }
        Text(
            "Away from home? Install Tailscale on the PC and this phone, sign in to both, and use the " +
                "\"Away (Tailscale)\" address the panel shows instead.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

// ---------------- Main screen ----------------

private fun local(t: OffsetDateTime) = t.atZoneSameInstant(ZoneId.systemDefault()).toLocalDateTime()

private val dayFmt = DateTimeFormatter.ofPattern("EEE d MMM")
private val timeFmt = DateTimeFormatter.ofPattern("h:mm a")

private fun whenText(t: OffsetDateTime): String {
    val l = local(t)
    val today = LocalDateTime.now().toLocalDate()
    val day = when (l.toLocalDate()) {
        today -> "Today"
        today.plusDays(1) -> "Tomorrow"
        else -> l.format(dayFmt)
    }
    return "$day ${l.format(timeFmt)}"
}

private fun ago(millis: Long): String {
    if (millis == 0L) return "never"
    val mins = (System.currentTimeMillis() - millis) / 60000
    return when {
        mins < 1 -> "just now"
        mins < 60 -> "$mins min ago"
        mins < 60 * 24 -> "${mins / 60} h ago"
        else -> "${mins / (60 * 24)} days ago"
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(store: CoreStore, resumeTick: Int, onUnpair: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var state by remember { mutableStateOf(store.view()) }
    var error by remember { mutableStateOf(store.lastError) }
    var lastSync by remember { mutableStateOf(store.lastSync) }
    var busy by remember { mutableStateOf(false) }
    var adding by remember { mutableStateOf(false) }
    var settings by remember { mutableStateOf(false) }

    fun refresh() {
        if (busy) return
        busy = true
        scope.launch {
            val err = withContext(Dispatchers.IO) { Sync.run(context) }
            state = store.view()
            error = err ?: ""
            lastSync = store.lastSync
            busy = false
        }
    }

    fun changed() {
        state = store.view()
        Reminders.schedule(context, state)
        Background.soon(context)
        refresh()
    }

    LaunchedEffect(resumeTick) { refresh() }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("CORE", color = Green, fontWeight = FontWeight.Bold) },
                actions = {
                    IconButton(onClick = { refresh() }) { Icon(Icons.Filled.Refresh, "Refresh") }
                    IconButton(onClick = { settings = true }) { Icon(Icons.Filled.Settings, "Settings") }
                },
            )
        },
        floatingActionButton = {
            FloatingActionButton(onClick = { adding = true }, containerColor = Green) {
                Icon(Icons.Filled.Add, "Add task")
            }
        },
    ) { pad ->
        LazyColumn(
            Modifier.fillMaxSize().padding(pad),
            contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 96.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            item {
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                val waiting = store.pending.size
                Text(
                    buildString {
                        append("Updated ${ago(lastSync)}")
                        if (waiting > 0) append(" · $waiting change${if (waiting == 1) "" else "s"} waiting to send")
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (error.isNotBlank()) {
                    Text(error, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                }
            }
            if (!Reminders.canBeExact(context)) {
                item {
                    InfoCard(
                        "Reminders may be a few minutes late until you allow exact alarms for CORE.",
                        "Allow",
                    ) {
                        if (Build.VERSION.SDK_INT >= 31) {
                            context.startActivity(
                                Intent(AndroidSettings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, Uri.parse("package:${context.packageName}"))
                            )
                        }
                    }
                }
            }
            nextUp(state)?.let { (title, at) -> item { NextUpCard(title, at) } }

            item { Header("Tasks") }
            val top = state.tasks.filter { it.parentId == null }
            if (top.isEmpty()) item { Muted("Nothing to do. Nice.") }
            items(top, key = { "t${it.id}" }) { task ->
                TaskRow(task, state.tasks.filter { it.parentId == task.id }) { id ->
                    store.queue("/phone/task/done", JSONObject().put("id", id).put("done", true))
                    changed()
                }
            }

            item { Header("Coming up") }
            if (state.events.isEmpty()) item { Muted("No events in the next 7 days.") }
            val byDay = state.events.groupBy { local(it.start).toLocalDate() }
            byDay.forEach { (day, events) ->
                item(key = "d$day") {
                    Text(
                        if (day == LocalDateTime.now().toLocalDate()) "Today" else day.format(dayFmt),
                        style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(top = 4.dp),
                    )
                }
                items(events, key = { "e${it.id}${it.start}" }) { EventRow(it) }
            }
        }
    }

    if (adding) {
        AddTaskDialog(onDismiss = { adding = false }) { title, due ->
            val body = JSONObject().put("title", title)
            if (due != null) {
                body.put("due", due.format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")))
                body.put("due_iso", due.atZone(ZoneId.systemDefault()).toOffsetDateTime().toString())
            }
            store.queue("/phone/task/add", body)
            adding = false
            changed()
        }
    }

    if (settings) {
        AlertDialog(
            onDismissRequest = { settings = false },
            title = { Text("Phone link") },
            text = { Text("Connected to CORE at ${store.address}.\n\nUnpair to connect with a new code or address. Changes not sent yet will be lost.") },
            confirmButton = {
                TextButton(onClick = {
                    Reminders.schedule(context, CoreState.EMPTY)
                    store.forget()
                    settings = false
                    onUnpair()
                }) { Text("Unpair", color = Red) }
            },
            dismissButton = { TextButton(onClick = { settings = false }) { Text("Close") } },
        )
    }
}

/** The next thing with a time: an event that hasn't finished, or a task with a due time. */
private fun nextUp(state: CoreState): Pair<String, OffsetDateTime>? {
    val now = OffsetDateTime.now()
    val ev = state.events.filter { !it.allDay && it.end.isAfter(now) }.minByOrNull { it.start }
        ?.let { it.title to it.start }
    val task = state.tasks.filter { it.due != null && it.due.isAfter(now) }.minByOrNull { it.due!! }
        ?.let { it.title to it.due!! }
    return listOfNotNull(ev, task).minByOrNull { it.second }
}

@Composable
private fun NextUpCard(title: String, at: OffsetDateTime) {
    val mins = java.time.Duration.between(OffsetDateTime.now(), at).toMinutes()
    val colour = when {
        mins <= 5 -> Red
        mins <= 15 -> Amber
        else -> Green
    }
    Card(
        Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Column(Modifier.padding(16.dp)) {
            Text("Next up", style = MaterialTheme.typography.labelMedium, color = colour)
            Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            Text(
                if (mins <= 0) "Now" else if (mins < 60) "in $mins min · ${whenText(at)}" else whenText(at),
                color = colour,
            )
        }
    }
}

@Composable
private fun InfoCard(text: String, button: String, onClick: () -> Unit) {
    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
        Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(text, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = onClick) { Text(button) }
        }
    }
}

@Composable
private fun Header(text: String) {
    Text(text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold,
        modifier = Modifier.padding(top = 12.dp))
}

@Composable
private fun Muted(text: String) {
    Text(text, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun TaskRow(task: TaskItem, steps: List<TaskItem>, onDone: (Int) -> Unit) {
    val overdue = task.due?.isBefore(OffsetDateTime.now()) == true
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(checked = false, enabled = !task.waiting, onCheckedChange = { onDone(task.id) })
            Column(Modifier.weight(1f)) {
                Text(task.title, fontWeight = if (task.priority == 1) FontWeight.Bold else FontWeight.Normal)
                val meta = listOfNotNull(
                    task.due?.let { (if (overdue) "Overdue · " else "") + whenText(it) },
                    if (task.waiting) "waiting to send to the PC" else null,
                ).joinToString(" · ")
                if (meta.isNotBlank()) {
                    Text(meta, style = MaterialTheme.typography.bodySmall,
                        color = if (overdue) Red else MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        steps.forEach { step ->
            Row(Modifier.padding(start = 32.dp), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = false, onCheckedChange = { onDone(step.id) })
                Text(step.title, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun EventRow(e: EventItem) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
        Text(
            if (e.allDay) "All day" else local(e.start).format(timeFmt),
            Modifier.width(76.dp), color = Green, style = MaterialTheme.typography.bodyMedium,
        )
        Column(Modifier.weight(1f)) {
            Text(e.title)
            if (e.location.isNotBlank()) {
                Text(e.location, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@Composable
private fun AddTaskDialog(onDismiss: () -> Unit, onAdd: (String, LocalDateTime?) -> Unit) {
    val context = LocalContext.current
    var title by remember { mutableStateOf("") }
    var due by remember { mutableStateOf<LocalDateTime?>(null) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("New task") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(value = title, onValueChange = { title = it }, label = { Text("What") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedButton(onClick = { pickDateTime(context, due) { due = it } }) {
                        Text(due?.let { "${it.format(dayFmt)} ${it.format(timeFmt)}" } ?: "Pick a due time")
                    }
                    if (due != null) TextButton(onClick = { due = null }) { Text("Clear") }
                }
            }
        },
        confirmButton = {
            TextButton(enabled = title.isNotBlank(), onClick = { onAdd(title.trim(), due) }) { Text("Add") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

private fun pickDateTime(context: Context, start: LocalDateTime?, onPicked: (LocalDateTime) -> Unit) {
    val s = start ?: LocalDateTime.now().plusHours(1).withMinute(0)
    DatePickerDialog(context, { _, y, m, d ->
        TimePickerDialog(context, { _, h, min ->
            onPicked(LocalDateTime.of(y, m + 1, d, h, min))
        }, s.hour, s.minute, false).show()
    }, s.year, s.monthValue - 1, s.dayOfMonth).show()
}
