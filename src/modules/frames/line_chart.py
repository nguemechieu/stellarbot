import pandas as pd
from PySide6.QtWidgets import QVBoxLayout, QWidget, QPushButton, QFileDialog, QHBoxLayout
from src.modules.frames.chart_canvas import MarketCanvas


class LineChart(QWidget):
    """A PyQt5 widget for displaying a line chart using mplfinance."""

    def __init__(self, parent=None, controller=None, df=None):
        """Initialize the line chart widget."""
        super().__init__(parent)
        self.setGeometry(
            0, 0,1530,780
        )
        # Ensure the 'Date' column is in datetime format before setting it as the index
        self.controller = controller
        self.canvas = None
        self.df = pd.DataFrame(df)
        if 'Date' not in self.df:
            self.df['Date'] = pd.Series(dtype='datetime64[ns]')
        self.df['Date'] = pd.to_datetime(self.df['Date'], errors='coerce')  # Convert 'Date' column to datetime
        self.df.dropna(subset=['Date'], inplace=True)
        self.df.set_index('Date', inplace=True)

        # Setup UI components
        self.setup_ui()

    def setup_ui(self):
        """Set up the UI with buttons and chart."""
        # Create layout for the widget
        layout = QVBoxLayout(self)

        # Create toolbar layout for buttons
        toolbar = QHBoxLayout()

        # Buttons for chart management
        add_chart_button = QPushButton("Add Chart", self)
        add_chart_button.clicked.connect(self.add_chart)
        toolbar.addWidget(add_chart_button)

        remove_chart_button = QPushButton("Remove Chart", self)
        remove_chart_button.clicked.connect(self.remove_chart)
        toolbar.addWidget(remove_chart_button)

        refresh_button = QPushButton("Refresh Data", self)
        refresh_button.clicked.connect(self.refresh_chart)
        toolbar.addWidget(refresh_button)

        save_button = QPushButton("Save Chart", self)
        save_button.clicked.connect(self.save_chart)
        toolbar.addWidget(save_button)

        layout.addLayout(toolbar)

        # Create the line chart
        self.create_line_chart()

    def create_line_chart(self):
        if self.canvas is None:
            self.canvas = MarketCanvas(self.df, "line", self)
            self.layout().addWidget(self.canvas)
        else:
            self.canvas.set_frame(self.df)

    def add_chart(self):
        """Simulate adding a new chart (placeholder functionality)."""
        print("Add Chart button clicked")

    def remove_chart(self):
        """Simulate removing a chart (placeholder functionality)."""
        print("Remove Chart button clicked")

    def refresh_chart(self):
        self.create_line_chart()

    def save_chart(self):
        if self.canvas:
            self.canvas.save_dialog()
