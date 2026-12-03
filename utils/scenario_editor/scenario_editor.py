import sys, math
import Resize_Trigger as rt
from PyQt6 import QtGui, QtWidgets, QtCore

from main_window import Ui_MainWindow

class MainWindow(QtWidgets.QMainWindow, Ui_MainWindow):
    def __init__(self, *args, obj=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.field_length = 14000
        self.field_width = 9000
        self.goal_length = 950
        self.goal_width = 2500
        self.goal_area_length = 1000
        self.goal_area_width = 4000
        self.penalty_area_length = 3000
        self.penalty_area_width = 6000
        self.penalty_mark_distance = 2000
        self.center_circle_diameter = 3000
        self.border_strip_width = 1000
        self.corner_arc_radius = 500
        self.line_width = 50
        self.penalty_mark_radius = 100

        self.setupUi(self)
        self.scenario_scene = QtWidgets.QGraphicsScene(self)
        self.scenario_viewer.setScene(self.scenario_scene)

        self.scenario_viewer.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.scenario_viewer.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        self.load_default_scene_config()

        self.render_scenario_button.clicked.connect(self.update_scene)
        self.division_selection.currentIndexChanged.connect(self.load_default_scene_config)
        self.matchup_selection.currentIndexChanged.connect(self.update_scene)
        self._resize_trigger = rt.ResizeTrigger(self, self.update_scene)

    def coord_field2scene(self, x, y, l, w, buffer):
        # Convert the coordinates to scene coordinates
        scene_x = x + l/2+buffer # add offset to center the field in the scene
        scene_y = y + w/2+buffer # add offset to center the field in the scene
        return scene_x, scene_y

    def load_default_scene_config(self):
        self.config_field_for_division()

        # goalies sit in the middle of their goal lines
        self.blue1_x.setValue(int(-self.field_length/2))
        self.red1_x.setValue(int(self.field_length/2))

        # two defenders stand in the middle of their field slightly skewed
        self.blue2_x.setValue(int(-self.field_length/4 - 500))
        self.blue3_x.setValue(int(-self.field_length/4 + 500))
        self.red2_x.setValue(int(self.field_length/4 - 500))
        self.red3_x.setValue(int(self.field_length/4 + 500))

        self.blue2_y.setValue(int(-self.field_width/4 - 500))
        self.blue3_y.setValue(int(self.field_width/4 + 500))
        self.red2_y.setValue(int(-self.field_width/4 - 500))
        self.red3_y.setValue(int(self.field_width/4 + 500))

        # two attackers stand close to the center field line
        self.blue4_x.setValue(-2000)
        self.blue5_x.setValue(-1000)
        self.red4_x.setValue(2000)
        self.red5_x.setValue(1000)

        self.blue4_y.setValue(int(-self.field_width/5))
        self.blue5_y.setValue(int(self.field_width/6))
        self.red4_y.setValue(int(self.field_width/5))
        self.red5_y.setValue(int(-self.field_width/6))

        self.update_scene()

    def setup_matchup_ui(self):
        player_lvl_2_objects = [self.blue2_x, self.blue2_y, self.bot_label_2, self.bot_x_label_2, self.bot_y_label_2, self.blue2_omega, self.blue2_theta, self.bot_angles_label_2, self.bot_head_label_2, self.bot_torso_label_2]
        player_lvl_3_objects = [self.blue3_x, self.blue3_y, self.bot_label_3, self.bot_x_label_3, self.bot_y_label_3, self.blue3_omega, self.blue3_theta, self.bot_angles_label_3, self.bot_head_label_3, self.bot_torso_label_3]
        player_lvl_4_objects = [self.blue4_x, self.blue4_y, self.bot_label_4, self.bot_x_label_4, self.bot_y_label_4, self.blue4_omega, self.blue4_theta, self.bot_angles_label_4, self.bot_head_label_4, self.bot_torso_label_4]
        player_lvl_5_objects = [self.blue5_x, self.blue5_y, self.bot_label_5, self.bot_x_label_5, self.bot_y_label_5, self.blue5_omega, self.blue5_theta, self.bot_angles_label_5, self.bot_head_label_5, self.bot_torso_label_5]
        opponent_lvl_2_objects = [self.red2_x, self.red2_y, self.opp_label_2, self.opp_x_label_2, self.opp_y_label_2, self.red2_omega, self.red2_theta, self.opp_angles_label_2, self.opp_head_label_2, self.opp_torso_label_2]
        opponent_lvl_3_objects = [self.red3_x, self.red3_y, self.opp_label_3, self.opp_x_label_3, self.opp_y_label_3, self.red3_omega, self.red3_theta, self.opp_angles_label_3, self.opp_head_label_3, self.opp_torso_label_3]
        opponent_lvl_4_objects = [self.red4_x, self.red4_y, self.opp_label_4, self.opp_x_label_4, self.opp_y_label_4, self.red4_omega, self.red4_theta, self.opp_angles_label_4, self.opp_head_label_4, self.opp_torso_label_4]
        opponent_lvl_5_objects = [self.red5_x, self.red5_y, self.opp_label_5, self.opp_x_label_5, self.opp_y_label_5, self.red5_omega, self.red5_theta, self.opp_angles_label_5, self.opp_head_label_5, self.opp_torso_label_5]

        # First enable everything
        all_object_lists = [player_lvl_2_objects, player_lvl_3_objects, player_lvl_4_objects, player_lvl_5_objects, opponent_lvl_2_objects, opponent_lvl_3_objects, opponent_lvl_4_objects, opponent_lvl_5_objects]
        for list in all_object_lists:
            for element in list:
                element.setEnabled(True)

        player_nr, opp_nr = self.matchup_selection.currentText().split("v")
        players = int(player_nr)
        opps = int(opp_nr)

        # then disable whatever is not needed
        to_disable = []
        if players < 2:
            to_disable.extend(player_lvl_2_objects)
            to_disable.extend(player_lvl_3_objects)
            to_disable.extend(player_lvl_4_objects)
            to_disable.extend(player_lvl_5_objects)
        elif players < 3:
            to_disable.extend(player_lvl_3_objects)
            to_disable.extend(player_lvl_4_objects)
            to_disable.extend(player_lvl_5_objects)
        elif players < 4:
            to_disable.extend(player_lvl_4_objects)
            to_disable.extend(player_lvl_5_objects)
        elif players < 5:
            to_disable.extend(player_lvl_5_objects)

        if opps < 2:
            to_disable.extend(opponent_lvl_2_objects)
            to_disable.extend(opponent_lvl_3_objects)
            to_disable.extend(opponent_lvl_4_objects)
            to_disable.extend(opponent_lvl_5_objects)
        elif opps < 3:
            to_disable.extend(opponent_lvl_3_objects)
            to_disable.extend(opponent_lvl_4_objects)
            to_disable.extend(opponent_lvl_5_objects)
        elif opps < 4:
            to_disable.extend(opponent_lvl_4_objects)
            to_disable.extend(opponent_lvl_5_objects)
        elif opps < 5:
            to_disable.extend(opponent_lvl_5_objects)

        for i in range(len(to_disable)):
            to_disable[i].setEnabled(False)

    def config_field_for_division(self):
        # get selected division and scenario
        selected_division = self.division_selection.currentText()

        # set field dimensions in mm based on selected division
        if selected_division == "HSL Small Division":
            self.field_length = 9000
            self.field_width = 6000
            self.goal_length = 750
            self.goal_width = 1850
            self.goal_area_length = 1000
            self.goal_area_width = 3000
            self.penalty_area_length = 2000
            self.penalty_area_width = 4000
            self.penalty_mark_distance = 1500
            self.center_circle_diameter = 1500
            self.border_strip_width = 1000
            self.corner_arc_radius = 0
            self.line_width = 50
            self.penalty_mark_radius = 100
        elif selected_division == "HSL Large Division":
            self.field_length = 22000
            self.field_width = 14000
            self.goal_length = 1500
            self.goal_width = 2850
            self.goal_area_length = 1000
            self.goal_area_width = 5000
            self.penalty_area_length = 3500
            self.penalty_area_width = 7000
            self.penalty_mark_distance = 2500
            self.center_circle_diameter = 4000
            self.border_strip_width = 1000
            self.corner_arc_radius = 1000
            self.line_width = 120
            self.penalty_mark_radius = 150
        else: # back to default: HSL Middle Division
            self.field_length = 14000
            self.field_width = 9000
            self.goal_length = 950
            self.goal_width = 2500
            self.goal_area_length = 1000
            self.goal_area_width = 4000
            self.penalty_area_length = 3000
            self.penalty_area_width = 6000
            self.penalty_mark_distance = 2000
            self.center_circle_diameter = 3000
            self.border_strip_width = 1000
            self.corner_arc_radius = 500
            self.line_width = 50
            self.penalty_mark_radius = 100

    def update_scene(self):
        # Clear the scene
        self.scenario_scene.clear()
        # Clear unused player data
        self.setup_matchup_ui()

        selected_scenario = self.matchup_selection.currentText()

        max_x = self.field_length + 2 * self.border_strip_width
        max_y = self.field_width + 2 * self.border_strip_width

        self.scenario_scene.setSceneRect(0, 0, max_x, max_y)
        grass_green = QtGui.QBrush(QtGui.QColor("#4C9A2A"))
        invisible_pen = QtGui.QPen(QtCore.Qt.PenStyle.NoPen)
        self.scenario_scene.addRect(0, 0, max_x, max_y, invisible_pen, grass_green)
        self.scenario_viewer.fitInView(self.scenario_scene.sceneRect(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)

        field_line_pen = QtGui.QPen(QtGui.QColor("#FFFFFF"))
        field_line_pen.setWidth(self.line_width)

        # Draw the field border
        self.scenario_scene.addRect(self.border_strip_width, self.border_strip_width, self.field_length, self.field_width, field_line_pen)

        # draw goals
        self.scenario_scene.addRect(self.border_strip_width-self.goal_length, self.border_strip_width+self.field_width/2-self.goal_width/2, self.goal_length, self.goal_width, field_line_pen)
        self.scenario_scene.addRect(self.border_strip_width+self.field_length, self.border_strip_width+self.field_width/2-self.goal_width/2, self.goal_length, self.goal_width, field_line_pen)

        # draw goal areas
        self.scenario_scene.addRect(self.border_strip_width, self.border_strip_width+self.field_width/2-self.goal_area_width/2, self.goal_area_length, self.goal_area_width, field_line_pen)
        self.scenario_scene.addRect(self.border_strip_width+self.field_length-self.goal_area_length, self.border_strip_width+self.field_width/2-self.goal_area_width/2, self.goal_area_length, self.goal_area_width, field_line_pen)

        # draw penalty areas
        self.scenario_scene.addRect(self.border_strip_width, self.border_strip_width+self.field_width/2-self.penalty_area_width/2, self.penalty_area_length, self.penalty_area_width, field_line_pen)
        self.scenario_scene.addRect(self.border_strip_width+self.field_length-self.penalty_area_length, self.border_strip_width+self.field_width/2-self.penalty_area_width/2, self.penalty_area_length, self.penalty_area_width, field_line_pen)

        # draw penalty marks and center mark
        self.scenario_scene.addEllipse(self.border_strip_width+self.penalty_mark_distance-self.penalty_mark_radius, self.border_strip_width+self.field_width/2-self.penalty_mark_radius, self.penalty_mark_radius*2, self.penalty_mark_radius*2, invisible_pen, QtGui.QBrush(QtGui.QColor("#FFFFFF")))
        self.scenario_scene.addEllipse(self.border_strip_width+self.field_length-self.penalty_mark_distance-self.penalty_mark_radius, self.border_strip_width+self.field_width/2-self.penalty_mark_radius, self.penalty_mark_radius*2, self.penalty_mark_radius*2, invisible_pen, QtGui.QBrush(QtGui.QColor("#FFFFFF")))
        self.scenario_scene.addEllipse(self.border_strip_width+self.field_length/2-self.penalty_mark_radius, self.border_strip_width+self.field_width/2-self.penalty_mark_radius, self.penalty_mark_radius*2, self.penalty_mark_radius*2, invisible_pen, QtGui.QBrush(QtGui.QColor("#FFFFFF")))

        # draw center line and center circle
        self.scenario_scene.addLine(self.border_strip_width+self.field_length/2, self.border_strip_width, self.border_strip_width+self.field_length/2, self.border_strip_width+self.field_width, field_line_pen)
        self.scenario_scene.addEllipse(self.border_strip_width+self.field_length/2-self.center_circle_diameter/2, self.border_strip_width+self.field_width/2-self.center_circle_diameter/2, self.center_circle_diameter, self.center_circle_diameter, field_line_pen)

        # draw player positions for the selected scenario
        player_nr, opponent_nr = selected_scenario.split("v")
        players = int(player_nr)
        opponents = int(opponent_nr)

        player_color = QtGui.QBrush(QtGui.QColor("#000080"))
        opponent_color = QtGui.QBrush(QtGui.QColor("#a00000"))

        players_positions = [(self.blue1_x.value(), self.blue1_y.value()),
                             (self.blue2_x.value(), self.blue2_y.value()),
                             (self.blue3_x.value(), self.blue3_y.value()),
                             (self.blue4_x.value(), self.blue4_y.value()),
                             (self.blue5_x.value(), self.blue5_y.value())]
        opponents_positions = [(self.red1_x.value(), self.red1_y.value()),
                               (self.red2_x.value(), self.red2_y.value()),
                               (self.red3_x.value(), self.red3_y.value()),
                               (self.red4_x.value(), self.red4_y.value()),
                               (self.red5_x.value(), self.red5_y.value())]
        players_orientations = [(self.blue1_theta.value(), self.blue1_omega.value()),
                                (self.blue2_theta.value(), self.blue2_omega.value()),
                                (self.blue3_theta.value(), self.blue3_omega.value()),
                                (self.blue4_theta.value(), self.blue4_omega.value()),
                                (self.blue5_theta.value(), self.blue5_omega.value())]
        opponents_orientations = [(self.red1_theta.value(), self.red1_omega.value()),
                                  (self.red2_theta.value(), self.red2_omega.value()),
                                  (self.red3_theta.value(), self.red3_omega.value()),
                                  (self.red4_theta.value(), self.red4_omega.value()),
                                  (self.red5_theta.value(), self.red5_omega.value())]

        player_pen = QtGui.QPen(QtGui.QColor("#0000DD"))
        opponent_pen = QtGui.QPen(QtGui.QColor("#DD0000"))

        robot_length = 180 # torso depth (length in the direction of movement)
        robot_width = 200 + 2 * 90 # torso width + 2 shoulders
        robot_head_width = 150 # Booster K1's approximate head width
        robot_horizontal_fov = 105 # Booster K1's horizontal field of view as per datasheet
        robot_viewing_depth = 3000 # a robot can see well for 3m

        torso_rect = QtCore.QRectF(-robot_length/2, -robot_width/2, robot_length, robot_width)
        view_arc_pen = QtGui.QPen(QtGui.QColor("#DDDDDD"),10)
        view_cone_pen = QtGui.QPen(QtGui.QColor("#11DDDDDD"),5)
        view_arc_brush = QtGui.QBrush(QtGui.QColor("#11DDDDDD"))
        

        for i in range(players):
            # extract the position and orientation for each player
            x, y = self.coord_field2scene(players_positions[i][0], players_positions[i][1], self.field_length, self.field_width, self.border_strip_width)
            t, w = players_orientations[i]
            # render player torso as an ellipse
            torso_item = QtWidgets.QGraphicsEllipseItem(torso_rect)
            torso_item.setPen(player_pen)
            torso_item.setBrush(player_color)
            torso_item.setPos(x, y)
            torso_item.setRotation(t)
            self.scenario_scene.addItem(torso_item)
            # render robot view cone (3m far) as an arc
            view_cone_rect = QtCore.QRectF(-robot_viewing_depth, -robot_viewing_depth, 2*robot_viewing_depth, 2*robot_viewing_depth)  # 3m radius
            view_cone_path = QtGui.QPainterPath()
            # Booster K1's horizontal FOV is 105 degrees, 0 degrees is at the 3 o'clock position, so for player robots exactly forward
            view_cone_start_angle = robot_horizontal_fov / 2  # degrees
            view_cone_span_angle = -robot_horizontal_fov  # degrees
            # draw arc with a radius matching the view depth of a robot, move to start first
            view_cone_path.arcMoveTo(view_cone_rect, view_cone_start_angle)
            view_cone_path.arcTo(view_cone_rect, view_cone_start_angle, view_cone_span_angle)
            view_arc_item = QtWidgets.QGraphicsPathItem(view_cone_path)
            view_arc_item.setPen(view_arc_pen)
            view_arc_item.setBrush(view_arc_brush)
            view_arc_item.setPos(x, y)
            view_arc_item.setRotation(t+w)  # rotate the arc to match the robot head's orientation
            self.scenario_scene.addItem(view_arc_item)
            # draw a triagle to indicate the robot's view cone
            view_cone_triangle = QtGui.QPolygonF([QtCore.QPointF(0, 0),
                                                  QtCore.QPointF(robot_viewing_depth * math.cos(math.radians(-robot_horizontal_fov/2)), robot_viewing_depth * math.sin(math.radians(-robot_horizontal_fov/2))),
                                                  QtCore.QPointF(robot_viewing_depth * math.cos(math.radians(robot_horizontal_fov/2)), robot_viewing_depth * math.sin(math.radians(robot_horizontal_fov/2)))])
            view_cone_triangle_item = QtWidgets.QGraphicsPolygonItem(view_cone_triangle)
            view_cone_triangle_item.setRotation(t+w)
            view_cone_triangle_item.setPos(x, y)
            view_cone_triangle_item.setPen(view_cone_pen)
            view_cone_triangle_item.setBrush(view_arc_brush)
            view_cone_triangle_item.setRotation(t+w)
            self.scenario_scene.addItem(view_cone_triangle_item)
            # render player head as circle on top
            self.scenario_scene.addEllipse(x-robot_head_width/2, y-robot_head_width/2, robot_head_width, robot_head_width, player_pen, QtGui.QBrush(QtGui.QColor("#0000FF")))
        for i in range(opponents):
            x, y = self.coord_field2scene(opponents_positions[i][0], opponents_positions[i][1], self.field_length, self.field_width, self.border_strip_width)
            t, w = opponents_orientations[i]
            torso_item = QtWidgets.QGraphicsEllipseItem(torso_rect)
            torso_item.setPen(opponent_pen)
            torso_item.setBrush(opponent_color)
            torso_item.setPos(x, y)
            torso_item.setRotation(t)
            self.scenario_scene.addItem(torso_item)
            self.scenario_scene.addEllipse(x-robot_head_width/2, y-robot_head_width/2, robot_head_width, robot_head_width, opponent_pen, QtGui.QBrush(QtGui.QColor("#FF0000")))

app = QtWidgets.QApplication(sys.argv)

window = MainWindow()
window.show()

#initial scene update
window.update_scene()




app.exec()



